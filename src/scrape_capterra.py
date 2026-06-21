"""Capterra scraper (products, categories, reviews).

Capterra (Gartner-owned) is behind heavy Cloudflare protection, so we use
@browser with google_get + bypass_cloudflare, and a residential proxy is
strongly recommended. We prefer schema.org JSON-LD with selector fallbacks.

Input formats accepted:
  - product : full product URL, e.g. "https://www.capterra.com/p/186596/Notion/"
  - category: full category URL, e.g. "https://www.capterra.com/project-management-software/"
  - reviews : product URL (review pages live at <product-url>/reviews/)
"""
import re

from botasaurus.browser import browser, Driver

from .load import load_soup
from .utils import (find_jsonld, safe_text, safe_attr, first, is_block_page,
                    parse_int_set, keep_review, extract_date, round_rating)

_CAT_NOISE = {"compare", "learn more", "visit website", "read reviews",
              "view profile", "see all", "show more", "get quote", "free trial"}


def _is_in(url):
    """True for capterra.in (India) URLs, which use different markup than .com."""
    return "capterra.in" in (url or "")


def _parse_in_reviews(soup, stars=None, years=None, max_reviews=None):
    """Parse capterra.in highlighted reviews (`.review-card` on the product page)."""
    out = []
    for card in soup.select(".review-card"):
        meta = [safe_text(d) for d in card.select(".fs-4")]
        rating_txt = safe_text(card.select_one(".star-rating-component .ms-1"))
        date = extract_date(card.get_text(" ", strip=True))
        if not keep_review(rating_txt, date, stars, years):
            continue
        avatar = card.select_one("img")  # .in uses a monogram SVG; photo is rare
        out.append({
            "title": safe_text(card.select_one("h3, .fw-bold")),
            "rating": rating_txt,
            "date": date,
            "reviewer": safe_text(card.select_one(".fw-600")),
            "reviewer_image": safe_attr(avatar, "src") or safe_attr(avatar, "data-src"),
            "reviewer_role": meta[0] if len(meta) > 0 else None,
            "reviewer_company": meta[1] if len(meta) > 1 else None,
            "usage": meta[2] if len(meta) > 2 else None,
            "pros": safe_text(card.select_one("[class*='pros'], [data-test*='pros']")),
            "cons": safe_text(card.select_one("[class*='cons'], [data-test*='cons']")),
            "body": safe_text(card.select_one("p, [class*='comment']")),
        })
        if max_reviews and len(out) >= max_reviews:
            break
    return out

_BLOCK_MSG = ("Capterra (Cloudflare) served a challenge and blocked this request "
              "(common once an IP is rate-limited). Supply a residential proxy "
              "via --proxy and/or scrape more slowly.")

BASE = "https://www.capterra.com"

# Headless; proxy read per-item from the data dict (set via main.py --proxy).
_BROWSER_OPTS = dict(
    headless=True,
    cache=True,
    max_retry=3,
    reuse_driver=True,
    block_images=True,
    wait_for_complete_page_load=False,  # return on DOMready, don't wait 60s for trackers
    output=None,
    parallel=3,
    proxy=lambda data: data.get("proxy"),
)


# --------------------------------------------------------------------------- #
# Product profile
# --------------------------------------------------------------------------- #
@browser(**_BROWSER_OPTS)
def scrape_capterra_product(driver: Driver, data):
    url = data["input"]
    soup = load_soup(driver, url)
    if is_block_page(soup):
        return {"url": url, "error": _BLOCK_MSG}

    product = find_jsonld(soup, "Product", "SoftwareApplication") or {}
    rating = product.get("aggregateRating", {}) or {}
    offers = product.get("offers", {}) or {}

    return {
        "name": first(product.get("name"), safe_text(soup.select_one("h1"))),
        "url": url,
        "logo": product.get("image"),
        "description": first(product.get("description"),
                             safe_attr(soup.select_one("meta[name='description']"), "content")),
        "rating": rating.get("ratingValue"),
        "review_count": first(rating.get("reviewCount"), rating.get("ratingCount")),
        "price": first(offers.get("price"), offers.get("lowPrice")),
        "currency": offers.get("priceCurrency"),
        "categories": _categories(soup),
        "rating_breakdown": _rating_breakdown(soup),
    }


def _categories(soup):
    """Categories from the breadcrumb trail (avoids footer nav noise)."""
    nodes = soup.select(
        "[class*='breadcrumb'] a, nav[aria-label*='readcrumb'] a, "
        "[data-testid*='breadcrumb'] a"
    )
    cats = [safe_text(a) for a in nodes if safe_text(a)]
    # drop generic crumbs like "Home" / "Capterra"
    cats = [c for c in cats if c.lower() not in ("home", "capterra", "all software")]
    return cats[:10]


def _rating_breakdown(soup):
    """Ease of use / functionality / value / support sub-ratings."""
    out = {}
    for row in soup.select("[class*='rating'] [class*='row'], [data-testid*='rating']"):
        label = safe_text(row.select_one("[class*='label'], span"))
        value = safe_text(row.select_one("[class*='value'], strong"))
        if label and value:
            out[label] = value
    return out


# --------------------------------------------------------------------------- #
# Category listing
# --------------------------------------------------------------------------- #
@browser(**_BROWSER_OPTS)
def scrape_capterra_category(driver: Driver, data):
    base_url = data["input"]

    cap = data.get("max_pages") or 50  # None => auto-paginate all

    # capterra.in directory: products link to /software/<id>/<slug>. Auto-paginate
    # via ?page=N, dedupe by software id, stop when a page adds nothing new.
    if _is_in(base_url):
        products, seen = [], set()
        page_no = 1
        while page_no <= cap:
            url = base_url if page_no == 1 else f"{base_url}?page={page_no}"
            soup = load_soup(driver, url, wait_selector="a[href*='/software/']",
                             timeout=40, settle=3)
            if is_block_page(soup):
                if page_no == 1:
                    return {"category": base_url, "site": "capterra.in",
                            "error": _BLOCK_MSG, "products": products}
                break
            before = len(products)
            for a in soup.select("a[href*='/software/']"):
                href = safe_attr(a, "href") or ""
                m = re.search(r"/software/(\d+)/([^/?#]+)", href)
                name = safe_text(a)
                if not m or not name or len(name) > 60:
                    continue
                sid = m.group(1)
                if sid in seen or name.lower() in _CAT_NOISE:
                    continue
                seen.add(sid)
                products.append({"name": name, "id": sid,
                                 "url": href if href.startswith("http") else "https://www.capterra.in" + href})
            if len(products) == before:  # no new products -> end of listing
                break
            page_no += 1
        return {"category": base_url, "site": "capterra.in", "pages_scraped": page_no,
                "count": len(products), "products": products}

    products, seen_com = [], set()
    page_no = 1
    while page_no <= cap:
        url = base_url if page_no == 1 else f"{base_url}?page={page_no}"
        soup = load_soup(driver, url)
        if is_block_page(soup):
            if page_no == 1:
                return {"category": base_url, "error": _BLOCK_MSG, "products": products}
            break
        cards = soup.select("[data-testid*='product'], [class*='product-card']")
        if not cards:
            break
        before = len(products)
        for card in cards:
            link = card.select_one("a[href*='/p/']")
            href = safe_attr(link, "href") or ""
            if href and href in seen_com:
                continue
            if href:
                seen_com.add(href)
            products.append({
                "name": safe_text(card.select_one("h2, h3, [class*='title']")),
                "url": href,
                "rating": safe_text(card.select_one("[class*='rating']")),
                "review_count": safe_text(card.select_one("[class*='review']")),
            })
        if len(products) == before:  # no new products -> end of listing
            break
        page_no += 1
    return {"category": base_url, "pages_scraped": page_no,
            "count": len(products), "products": products}


# --------------------------------------------------------------------------- #
# Reviews (paginated)
# --------------------------------------------------------------------------- #
@browser(**_BROWSER_OPTS)
def scrape_capterra_reviews(driver: Driver, data):
    base = data["input"].rstrip("/")
    stars = parse_int_set(data.get("stars"))
    years = parse_int_set(data.get("years"))
    max_reviews = data.get("max_reviews")

    # capterra.in: highlighted reviews live on the PRODUCT page (no /reviews/ path)
    # with a different markup. Handle it with the dedicated .in parser.
    if _is_in(base):
        soup = load_soup(driver, base.split("?")[0], wait_selector=".review-card",
                         timeout=40, settle=3)
        if is_block_page(soup):
            return {"product": base, "error": _BLOCK_MSG, "reviews": []}
        revs = _parse_in_reviews(soup, stars, years, max_reviews)
        return {"product": base, "site": "capterra.in", "count": len(revs),
                "filters": {"stars": sorted(stars) if stars else None,
                            "years": sorted(years) if years else None},
                "reviews": revs}

    reviews_url = base if base.endswith("reviews") else f"{base}/reviews/"
    max_pages = data.get("max_pages") or 3
    reviews = []

    for page_no in range(1, max_pages + 1):
        url = reviews_url if page_no == 1 else f"{reviews_url}?page={page_no}"
        soup = load_soup(driver, url)
        if is_block_page(soup):
            return {"product": base, "error": _BLOCK_MSG, "reviews": reviews}
        cards = soup.select("[class*='review-card'], [itemprop='review']")
        if not cards:
            break
        for card in cards:
            avatar = card.select_one("img[class*='avatar'], img[class*='photo'], "
                                     "[class*='avatar'] img, [itemprop='author'] img")
            rating = safe_attr(card.select_one("[itemprop='ratingValue']"), "content")
            date = safe_attr(card.select_one("time, [itemprop='datePublished']"), "datetime")
            if not keep_review(rating, date, stars, years):
                continue
            reviews.append({
                "title": safe_text(card.select_one("[class*='title'], [itemprop='name']")),
                "rating": rating,
                "date": date,
                "reviewer": safe_text(card.select_one("[class*='reviewer'], [itemprop='author']")),
                "reviewer_image": safe_attr(avatar, "src") or safe_attr(avatar, "data-src"),
                "job_title": safe_text(card.select_one("[class*='job'], [class*='role']")),
                "company_size": safe_text(card.select_one("[class*='company-size'], [class*='size']")),
                "pros": safe_text(card.select_one("[class*='pros']")),
                "cons": safe_text(card.select_one("[class*='cons']")),
                "body": safe_text(card.select_one("[itemprop='reviewBody'], [class*='comment']")),
            })
            if max_reviews and len(reviews) >= max_reviews:
                return {"product": base, "count": len(reviews), "reviews": reviews}
    return {"product": base, "count": len(reviews), "reviews": reviews}
