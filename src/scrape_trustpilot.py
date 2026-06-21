"""Trustpilot scraper (companies, categories, reviews).

Trustpilot is now behind Cloudflare, so plain HTTP returns 403. We use a
HEADLESS browser to clear the challenge once (reuse_driver keeps the solved
session), then read the __NEXT_DATA__ JSON blob each page exposes.

Input formats accepted:
  - company : domain like "porkbun.com" or a full /review/<domain> URL
  - category: category id like "electronics_technology" or /categories/<id> URL
  - reviews : same as company (paginated review extraction)
"""
from botasaurus.browser import browser, Driver

from .load import load_soup
from .utils import (parse_next_data, slugify_input, first,
                    parse_int_set, keep_review)

TP_USER = "https://www.trustpilot.com/users/{id}"

BASE = "https://www.trustpilot.com"

_OPTS = dict(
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


def _next_data(driver, url):
    soup = load_soup(driver, url)
    return parse_next_data(soup)


# --------------------------------------------------------------------------- #
# Company profile
# --------------------------------------------------------------------------- #
@browser(**_OPTS)
def scrape_trustpilot_company(driver: Driver, data):
    domain = slugify_input(data["input"])
    nd = _next_data(driver, f"{BASE}/review/{domain}")
    if not nd:
        return {"input": domain, "error": "Could not load __NEXT_DATA__"}

    page = nd["props"]["pageProps"]
    bu = page.get("businessUnit", {})
    return {
        "id": bu.get("id"),
        "name": bu.get("displayName"),
        "domain": bu.get("identifyingName"),
        "website": first(bu.get("websiteUrl"), bu.get("contactInfo", {}).get("website")),
        "logo": bu.get("profileImageUrl"),
        "trust_score": bu.get("trustScore"),
        "review_count": bu.get("numberOfReviews"),
        "stars": bu.get("stars"),
        "verification": bu.get("verification", {}),
        "claimed": bu.get("isClaimed"),
        "categories": [
            {"id": c.get("id"), "name": c.get("name"), "rank": c.get("rank")}
            for c in bu.get("categories", [])
        ],
        "address": first(bu.get("location"), bu.get("contactInfo", {})),
        "contact": bu.get("contactInfo", {}),
    }


# --------------------------------------------------------------------------- #
# Category listing
# --------------------------------------------------------------------------- #
@browser(**_OPTS)
def scrape_trustpilot_category(driver: Driver, data):
    category = slugify_input(data["input"])
    cap = data.get("max_pages") or 50  # None => auto-paginate all
    companies = []

    for page_no in range(1, cap + 1):
        url = f"{BASE}/categories/{category}?page={page_no}"
        nd = _next_data(driver, url)
        if not nd:
            break
        businesses = nd["props"]["pageProps"].get("businessUnits", [])
        if not businesses:  # no more pages
            break
        for b in businesses:
            companies.append({
                "id": b.get("id"),
                "name": b.get("displayName"),
                "domain": b.get("identifyingName"),
                "trust_score": b.get("trustScore"),
                "review_count": b.get("numberOfReviews"),
                "stars": b.get("stars"),
            })
    return {"category": category, "count": len(companies), "companies": companies}


# --------------------------------------------------------------------------- #
# Reviews (paginated)
# --------------------------------------------------------------------------- #
@browser(**_OPTS)
def scrape_trustpilot_reviews(driver: Driver, data):
    domain = slugify_input(data["input"])
    max_pages = data.get("max_pages") or 3
    stars = parse_int_set(data.get("stars"))
    years = parse_int_set(data.get("years"))
    max_reviews = data.get("max_reviews")
    reviews = []

    for page_no in range(1, max_pages + 1):
        url = f"{BASE}/review/{domain}?page={page_no}"
        nd = _next_data(driver, url)
        if not nd:
            break
        page_reviews = nd["props"]["pageProps"].get("reviews", [])
        if not page_reviews:
            break
        for r in page_reviews:
            consumer = r.get("consumer", {})
            published = r.get("dates", {}).get("publishedDate")
            rating = r.get("rating")
            if not keep_review(rating, published, stars, years):
                continue
            reviews.append({
                "id": r.get("id"),
                "title": r.get("title"),
                "text": r.get("text"),
                "rating": rating,
                "verified": r.get("labels", {}).get("verification", {}).get("isVerified"),
                "date": published,
                "experience_date": r.get("dates", {}).get("experiencedDate"),
                "likes": r.get("likes"),
                "language": r.get("language"),
                "has_company_reply": bool(r.get("reply")),
                "company_reply": (r.get("reply") or {}).get("message"),
                "reviewer_name": consumer.get("displayName"),
                "reviewer_image": consumer.get("imageUrl") or None,
                "reviewer_has_image": consumer.get("hasImage"),
                "reviewer_id": consumer.get("id"),
                "reviewer_profile_url": TP_USER.format(id=consumer["id"]) if consumer.get("id") else None,
                "reviewer_country": consumer.get("countryCode"),
                "reviewer_verified": consumer.get("isVerified"),
                "reviewer_review_count": consumer.get("numberOfReviews"),
            })
            if max_reviews and len(reviews) >= max_reviews:
                return {"domain": domain, "count": len(reviews),
                        "filters": {"stars": sorted(stars) if stars else None,
                                    "years": sorted(years) if years else None},
                        "reviews": reviews}
    return {"domain": domain, "count": len(reviews),
            "filters": {"stars": sorted(stars) if stars else None,
                        "years": sorted(years) if years else None},
            "reviews": reviews}
