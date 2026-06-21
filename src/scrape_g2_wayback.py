"""G2 scraper via the Wayback Machine (no proxy, no DataDome).

G2.com is protected by DataDome and blocks datacenter IPs. The Internet Archive
keeps full snapshots of G2 product pages that are NOT behind DataDome and still
contain the schema.org JSON-LD + microdata (rating, review count, categories,
and individual reviews). This module scrapes those archived snapshots.

Trade-off: data is point-in-time (the latest archived snapshot), not strictly
live. For live data you need a residential proxy (see scrape_g2.py).

Input formats accepted (same as the live G2 scraper):
  - product : full product URL or slug, e.g. "notion" or
              "https://www.g2.com/products/notion/reviews"
  - reviews : same as product (reads the ~10 reviews per archived page)
  - category: category slug/URL, e.g. "crm" or a full /categories/<slug> URL
"""
from botasaurus.request import request, Request
from botasaurus.soupify import soupify

from .utils import (find_jsonld, safe_text, safe_attr, first, slugify_input,
                    parse_int_set, keep_review)

G2 = "https://www.g2.com"
AVAILABLE = "https://archive.org/wayback/available?url={url}"
# CDX fallback: newest 200-status snapshot for the URL.
CDX = ("http://web.archive.org/cdx/search/cdx?url={url}&output=json"
       "&filter=statuscode:200&collapse=timestamp:8&limit=-5")
# `id_` suffix returns the ORIGINAL archived bytes (no Wayback toolbar wrapper).
RAW = "https://web.archive.org/web/{ts}id_/{url}"

_OPTS = dict(cache=True, max_retry=3, output=None,
             proxy=lambda data: data.get("proxy"))


def _product_url(value):
    if value.startswith("http"):
        return value
    return f"{G2}/products/{slugify_input(value)}/reviews"


def _category_url(value):
    if value.startswith("http"):
        return value
    return f"{G2}/categories/{slugify_input(value)}"


def _latest_snapshot(req, target_url):
    """Return (timestamp, snapshot_url) for the newest archived snapshot.

    Tries the availability API first, falls back to the CDX API (more reliable)
    if availability returns nothing.
    """
    try:
        data = req.get(AVAILABLE.format(url=target_url)).json()
        snap = (data.get("archived_snapshots") or {}).get("closest")
        if snap and snap.get("status") == "200":
            return snap.get("timestamp"), snap.get("url")
    except Exception:
        pass

    # CDX fallback — last row is the most recent snapshot.
    try:
        rows = req.get(CDX.format(url=target_url)).json()
        if len(rows) > 1:  # row 0 is the header
            ts = rows[-1][1]
            return ts, RAW.format(ts=ts, url=target_url)
    except Exception:
        pass
    return None, None


def _list_snapshots(req, target_url, limit=8):
    """Return up to `limit` snapshot timestamps for a URL, newest first."""
    try:
        rows = req.get(CDX.format(url=target_url)).json()
    except Exception:
        return []
    # row 0 is the CDX header; column 1 is the timestamp.
    return [r[1] for r in rows[1:]][::-1][:limit]


def _fetch_ts(req, ts, target_url):
    """Fetch a specific snapshot timestamp, return soup."""
    resp = req.get(RAW.format(ts=ts, url=target_url))
    html = getattr(resp, "content", None)
    if isinstance(html, (bytes, bytearray)):
        html = html.decode("utf-8", errors="replace")
    else:
        html = resp.text
    return soupify(html)


def _fetch_archived(req, target_url):
    """Fetch the latest archived snapshot of target_url, return (soup, ts)."""
    ts, _ = _latest_snapshot(req, target_url)
    if not ts:
        return None, None
    raw = RAW.format(ts=ts, url=target_url)
    resp = req.get(raw)
    # Archived G2 bytes are valid UTF-8 — decode them directly (soupify's
    # resp.text path mis-detects the charset and mojibakes accented names).
    html = getattr(resp, "content", None)
    if isinstance(html, (bytes, bytearray)):
        html = html.decode("utf-8", errors="replace")
    else:
        html = resp.text
    return soupify(html), ts


def _avatar_map(soup):
    """Map reviewer name -> profile-picture URL.

    G2 lazy-loads avatars: the real URL is in `data-deferred-image-src` and the
    `alt`/`title` holds the reviewer's display name.
    """
    out = {}
    for img in soup.select("img.avatar__user-image, img[ue='deferred-image']"):
        name = safe_attr(img, "alt") or safe_attr(img, "title")
        src = safe_attr(img, "data-deferred-image-src")
        if name and src and name not in out:
            out[name] = src
    return out


def _parse_reviews(soup, stars=None, years=None, max_reviews=None):
    avatars = _avatar_map(soup)
    reviews = []
    for card in soup.select("[itemprop='review']"):
        reviewer = safe_text(card.select_one("[itemprop='author'] [itemprop='name']")) \
            or safe_attr(card.select_one("[itemprop='author'] meta[itemprop='name']"), "content") \
            or safe_text(card.select_one("[itemprop='author']"))
        rating = first(
            safe_attr(card.select_one("[itemprop='ratingValue']"), "content"),
            safe_text(card.select_one("[itemprop='ratingValue']")))
        date = first(
            safe_attr(card.select_one("[itemprop='datePublished']"), "content"),
            safe_attr(card.select_one("time"), "datetime"),
            safe_text(card.select_one("[itemprop='datePublished']")))
        if not keep_review(rating, date, stars, years):
            continue
        reviews.append({
            "title": safe_text(card.select_one("[itemprop='name']")),
            "rating": rating,
            "date": date,
            "reviewer": reviewer,
            "reviewer_image": avatars.get(reviewer),
            "reviewer_url": safe_attr(card.select_one("[itemprop='author'] a, a[href*='/users/']"), "href"),
            "body": safe_text(card.select_one("[itemprop='reviewBody']")),
        })
        if max_reviews and len(reviews) >= max_reviews:
            break
    return reviews


# --------------------------------------------------------------------------- #
# Product profile
# --------------------------------------------------------------------------- #
@request(**_OPTS)
def scrape_g2_product_wayback(req: Request, data):
    target = _product_url(data["input"])
    soup, ts = _fetch_archived(req, target)
    if soup is None:
        return {"input": data["input"], "error": "No Wayback snapshot found for this G2 URL."}

    product = find_jsonld(soup, "Product") or {}
    rating = product.get("aggregateRating", {}) or {}

    return {
        "source": "wayback",
        "snapshot": ts,
        "name": first(product.get("name"),
                      safe_attr(soup.select_one("[itemprop='name']"), "content"),
                      safe_text(soup.select_one("h1"))),
        "url": target,
        "rating": first(rating.get("ratingValue"),
                        safe_attr(soup.select_one("meta[itemprop='ratingValue']"), "content")),
        "review_count": first(rating.get("reviewCount"),
                              safe_attr(soup.select_one("meta[itemprop='reviewCount']"), "content")),
        "description": first(product.get("description"),
                             safe_attr(soup.select_one("meta[name='description']"), "content")),
        "categories": sorted({safe_text(a) for a in soup.select("a[href*='/categories/']")
                              if safe_text(a)})[:15],
        "reviews_on_page": len(soup.select("[itemprop='review']")),
    }


# --------------------------------------------------------------------------- #
# Reviews
# --------------------------------------------------------------------------- #
@request(**_OPTS)
def scrape_g2_reviews_wayback(req: Request, data):
    target = _product_url(data["input"])
    stars = parse_int_set(data.get("stars"))
    years = parse_int_set(data.get("years"))
    max_reviews = data.get("max_reviews")

    # Review microdata isn't captured in every snapshot (G2 loads reviews in an
    # AJAX frame). Walk recent snapshots newest-first until one has reviews.
    timestamps = _list_snapshots(req, target, limit=8)
    if not timestamps:
        ts, _ = _latest_snapshot(req, target)
        timestamps = [ts] if ts else []
    if not timestamps:
        return {"input": data["input"], "error": "No Wayback snapshot found for this G2 URL."}

    used_ts, reviews, tried = None, [], []
    for ts in timestamps:
        soup = _fetch_ts(req, ts, target)
        if not soup.select("[itemprop='review']"):
            tried.append(ts)
            continue
        used_ts = ts
        reviews = _parse_reviews(soup, stars, years, max_reviews)
        break

    if used_ts is None:
        return {"input": data["input"], "url": target, "count": 0, "reviews": [],
                "error": "No archived snapshot exposed review microdata.",
                "snapshots_tried": timestamps}
    return {"source": "wayback", "snapshot": used_ts, "url": target,
            "snapshots_skipped": tried,
            "filters": {"stars": sorted(stars) if stars else None,
                        "years": sorted(years) if years else None},
            "count": len(reviews), "reviews": reviews}


# --------------------------------------------------------------------------- #
# Category listing
# --------------------------------------------------------------------------- #
@request(**_OPTS)
def scrape_g2_category_wayback(req: Request, data):
    target = _category_url(data["input"])
    soup, ts = _fetch_archived(req, target)
    if soup is None:
        return {"input": data["input"], "error": "No Wayback snapshot found for this G2 category."}
    products = []
    seen = set()
    for a in soup.select("a[href*='/products/']"):
        href = safe_attr(a, "href")
        name = safe_text(a)
        if not href or not name or href in seen:
            continue
        seen.add(href)
        products.append({"name": name, "url": href})
    return {"source": "wayback", "snapshot": ts, "category": data["input"],
            "count": len(products), "products": products}
