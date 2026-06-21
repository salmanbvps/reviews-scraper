"""G2 scraper (products, categories, reviews).

G2 is behind Cloudflare, so we use @browser with google_get + bypass_cloudflare.
Product/rating/review data is exposed via schema.org JSON-LD, which we prefer
over brittle CSS selectors, with selector fallbacks.

Input formats accepted:
  - product : full product URL or slug, e.g.
              "https://www.g2.com/products/notion/reviews" or "notion"
  - category: full category URL or slug, e.g.
              "https://www.g2.com/categories/crm" or "crm"
  - reviews : same as product (paginated)
"""
import re

from botasaurus.browser import browser, Driver

from .load import load_soup
from .utils import (find_jsonld, safe_text, safe_attr, slugify_input, first,
                    is_block_page, parse_int_set, keep_review, extract_date)

_BLOCK_MSG = ("G2 is protected by DataDome and blocked this request. "
              "Supply a residential proxy via --proxy (and consider a CAPTCHA "
              "solver) to scrape G2.")

# Safety cap when auto-paginating a category (no --max-pages given).
_CAT_PAGE_CAP = 50

# Link texts on a category page that aren't product names.
_NOISE = {"show more", "show less", "compare", "save", "write a review",
          "learn more", "see all", "view profile", "get a quote", "visit website",
          "claim your profile", "details", "reviews", "pricing", "alternatives"}

BASE = "https://www.g2.com"

# Shared browser config — headless, with residential proxy recommended for volume.
# proxy is read per-item from the data dict (set via main.py --proxy).
# G2 uses DataDome, which detects headless browsers. Headful + a residential
# proxy clears DataDome's JS device-check (verified), but only ~part of the time
# per IP. So: reuse_driver=False + max_retry so each retry spawns a fresh driver
# with a new rotating-proxy IP; raise on block to trigger those retries.
# close_on_crash=True avoids botasaurus's interactive debug prompt on final fail.
_BROWSER_OPTS = dict(
    headless=False,
    cache=True,
    max_retry=6,
    reuse_driver=False,
    close_on_crash=True,
    block_images=True,
    wait_for_complete_page_load=False,
    output=None,
    proxy=lambda data: data.get("proxy"),
)


def _product_url(value):
    if value.startswith("http"):
        return value.split("?")[0].rstrip("/")
    return f"{BASE}/products/{slugify_input(value)}/reviews"


def _reviews_url(value, page_no, stars):
    """Build a G2 reviews URL, using G2's server-side star filter when given.

    G2 filters low/high star reviews via `filters[nps_score][]=N` (N=1..5),
    so requesting 1-2 star reviews returns them directly instead of digging
    through pages of positive reviews.
    """
    base = _product_url(value)
    params = []
    if stars:
        params += [f"filters[nps_score][]={s}" for s in sorted(stars)]
    if page_no > 1:
        params.append(f"page={page_no}")
    return base + ("?" + "&".join(params) if params else "")


def _category_url(value):
    if value.startswith("http"):
        return value
    return f"{BASE}/categories/{slugify_input(value)}"


# --------------------------------------------------------------------------- #
# Product profile
# --------------------------------------------------------------------------- #
@browser(**_BROWSER_OPTS)
def scrape_g2_product(driver: Driver, data):
    url = _product_url(data["input"])
    soup = load_soup(driver, url, wait_selector="[itemprop='ratingValue'], [itemprop='review']",
                     timeout=45, settle=3)
    if is_block_page(soup):
        raise RuntimeError(_BLOCK_MSG)  # triggers retry with a fresh proxy IP

    product = find_jsonld(soup, "Product") or {}
    rating = product.get("aggregateRating", {}) or {}

    return {
        "name": first(product.get("name"), safe_text(soup.select_one("h1"))),
        "url": url,
        "logo": first(product.get("image"),
                      safe_attr(soup.select_one("img[alt*='logo' i]"), "src")),
        "description": first(product.get("description"),
                             safe_attr(soup.select_one("meta[name='description']"), "content")),
        "rating": rating.get("ratingValue"),
        "review_count": first(rating.get("reviewCount"), rating.get("ratingCount")),
        "best_rating": rating.get("bestRating"),
        "star_distribution": _star_distribution(soup),
        "categories": [safe_text(a) for a in soup.select("a[href*='/categories/']")][:10],
    }


def _star_distribution(soup):
    """Best-effort extraction of the 5->1 star breakdown."""
    dist = {}
    for row in soup.select("[class*='histogram'] [class*='bar'], [data-star]"):
        label = safe_attr(row, "data-star") or safe_text(row.select_one("[class*='label']"))
        value = safe_text(row.select_one("[class*='count'], [class*='value']"))
        if label and value:
            dist[label] = value
    return dist


# --------------------------------------------------------------------------- #
# Category listing
# --------------------------------------------------------------------------- #
@browser(**_BROWSER_OPTS)
def scrape_g2_category(driver: Driver, data):
    base_url = _category_url(data["input"])
    cap = data.get("max_pages") or _CAT_PAGE_CAP  # None => auto-paginate all
    products = []
    seen = set()

    page_no = 1
    while page_no <= cap:
        url = base_url if page_no == 1 else f"{base_url}?page={page_no}"
        soup = load_soup(driver, url, wait_selector="[class*='product-listing'], a[href*='/products/']",
                         timeout=45, settle=3)
        if is_block_page(soup):
            if page_no == 1:
                raise RuntimeError(_BLOCK_MSG)  # retry with fresh proxy IP
            break
        # Live G2 category markup varies; extract products from links to
        # /products/<slug>/ — dedupe by slug, keep the link that has a name,
        # and skip nav/noise ("Show More", empty, "Compare", etc.).
        before = len(products)
        for a in soup.select("a[href*='/products/']"):
            href = safe_attr(a, "href") or ""
            m = re.search(r"/products/([^/?#]+)", href)
            if not m:
                continue
            slug = m.group(1)
            if slug in ("search", "compare") or slug in seen:
                continue
            name = safe_text(a)
            if not name or len(name) > 60 or name.lower() in _NOISE:
                continue
            seen.add(slug)
            products.append({"name": name, "slug": slug,
                             "url": href if href.startswith("http") else BASE + href})
        if len(products) == before:  # page added nothing new -> end of listing
            break
        page_no += 1
    return {"category": data["input"], "pages_scraped": page_no,
            "count": len(products), "products": products}


# --------------------------------------------------------------------------- #
# Reviews (paginated)
# --------------------------------------------------------------------------- #
@browser(**_BROWSER_OPTS)
def scrape_g2_reviews(driver: Driver, data):
    max_pages = data.get("max_pages") or 3
    stars = parse_int_set(data.get("stars"))
    years = parse_int_set(data.get("years"))
    max_reviews = data.get("max_reviews")
    reviews = []

    for page_no in range(1, max_pages + 1):
        url = _reviews_url(data["input"], page_no, stars)
        soup = load_soup(driver, url, wait_selector="[itemprop='review']", timeout=45, settle=3)
        if is_block_page(soup):
            if page_no == 1:
                raise RuntimeError(_BLOCK_MSG)  # retry with fresh proxy IP
            break
        cards = soup.select("[itemprop='review'], [class*='paper'][class*='review']")
        if not cards:
            # These products have reviews; an empty page-1 means DataDome cleared
            # to a shell that didn't render — retry with a fresh proxy IP.
            if page_no == 1:
                raise RuntimeError("G2 page rendered without reviews; retrying")
            break
        for card in cards:
            avatar = card.select_one("img.avatar__user-image, img[ue='deferred-image']")
            rating = first(
                safe_attr(card.select_one("[itemprop='ratingValue']"), "content"),
                safe_text(card.select_one("[itemprop='ratingValue']")))
            date = first(
                safe_attr(card.select_one("[itemprop='datePublished'], time"), "datetime"),
                safe_attr(card.select_one("meta[itemprop='datePublished']"), "content"),
                extract_date(card.get_text(" ", strip=True)))
            if not keep_review(rating, date, stars, years):
                continue
            reviews.append({
                "title": safe_text(card.select_one("[itemprop='name'], [class*='review__title']")),
                "rating": rating,
                "date": date,
                "reviewer": safe_text(card.select_one("[itemprop='author'], [class*='reviewer']")),
                "reviewer_image": safe_attr(avatar, "data-deferred-image-src") or safe_attr(avatar, "src"),
                "body": safe_text(card.select_one("[itemprop='reviewBody'], [class*='review__body']")),
            })
            if max_reviews and len(reviews) >= max_reviews:
                break
        if max_reviews and len(reviews) >= max_reviews:
            break
    return {"product": data["input"], "count": len(reviews),
            "filters": {"stars": sorted(stars) if stars else None,
                        "years": sorted(years) if years else None},
            "reviews": reviews}
