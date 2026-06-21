"""Shared helpers for all scrapers."""
import json
import re


def safe_text(node, default=None):
    """Return stripped text of a BeautifulSoup node, or default if missing."""
    if node is None:
        return default
    return node.get_text(strip=True)


def safe_attr(node, attr, default=None):
    if node is None:
        return default
    return node.get(attr, default)


def parse_jsonld(soup):
    """Return a list of all JSON-LD objects embedded in a page.

    G2 and Capterra both expose Product/AggregateRating/Review data as
    schema.org JSON-LD, which is far more stable than CSS selectors.
    """
    blocks = []
    for tag in soup.find_all("script", {"type": "application/ld+json"}):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, list):
            blocks.extend(data)
        else:
            blocks.append(data)
    return blocks


def find_jsonld(soup, *types):
    """Return the first JSON-LD block whose @type matches one of *types."""
    wanted = {t.lower() for t in types}
    for block in parse_jsonld(soup):
        btype = block.get("@type", "")
        btypes = btype if isinstance(btype, list) else [btype]
        if any(str(t).lower() in wanted for t in btypes):
            return block
    return None


def parse_next_data(soup):
    """Parse Trustpilot's __NEXT_DATA__ blob into a dict (or None)."""
    tag = soup.select_one("#__NEXT_DATA__")
    if tag is None:
        return None
    try:
        return json.loads(tag.string)
    except (json.JSONDecodeError, TypeError):
        return None


def slugify_input(value):
    """Strip a full URL down to its last meaningful path segment / slug."""
    value = value.strip().rstrip("/")
    m = re.search(r"/([^/]+)/?$", value)
    return m.group(1) if m else value


_BLOCK_MARKERS = ("captcha-delivery", "datadome", "verifying connection",
                  "just a moment", "access denied", "attention required")


def is_block_page(soup):
    """True if the page looks like a bot-challenge / block interstitial."""
    title = (soup.title.string if soup.title else "") or ""
    html = str(soup)[:4000].lower()
    if len(str(soup)) < 6000 and any(m in html for m in _BLOCK_MARKERS):
        return True
    return any(m in title.lower() for m in _BLOCK_MARKERS)


def first(*values):
    """Return the first non-None, non-empty value."""
    for v in values:
        if v not in (None, "", [], {}):
            return v
    return None


# --------------------------------------------------------------------------- #
# Review filtering (shared by all review scrapers)
# --------------------------------------------------------------------------- #
def parse_int_set(value):
    """Parse a comma-separated string/list of ints into a set (or None)."""
    if not value:
        return None
    if isinstance(value, (set, list, tuple)):
        items = value
    else:
        items = str(value).split(",")
    out = set()
    for it in items:
        try:
            out.add(int(str(it).strip()))
        except (ValueError, TypeError):
            continue
    return out or None


def round_rating(rating):
    """Coerce a rating ('4.6', 4.6, '5.0', 5) to a rounded int, or None."""
    try:
        return int(round(float(rating)))
    except (ValueError, TypeError):
        return None


_DATE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})"                              # 2025-12-01
    r"|([A-Z][a-z]{2,8}\s+\d{1,2},\s*\d{4})"           # December 1, 2025
    r"|(\d{1,2}\s+[A-Z][a-z]{2,8}\s+\d{4})"            # 17 January 2025
    r"|(\d{1,2}/\d{1,2}/\d{4})"                         # 12/01/2025
)


def extract_date(text):
    """Find the first date-like substring in free text, or None."""
    if not text:
        return None
    m = _DATE_RE.search(text)
    return m.group(0) if m else None


def review_year(date_str):
    """Extract a 4-digit year from an ISO-ish date string, or None."""
    if not date_str:
        return None
    m = re.search(r"(19|20)\d{2}", str(date_str))
    return int(m.group(0)) if m else None


def keep_review(rating, date_str, stars=None, years=None):
    """Return True if a review passes the star/year filters (AND-combined)."""
    if stars:
        r = round_rating(rating)
        if r is None or r not in stars:
            return False
    if years:
        y = review_year(date_str)
        if y is None or y not in years:
            return False
    return True
