# Reviews Scraper — G2 · Capterra · Trustpilot

A unified Python scraper that
extracts **products / companies**, **categories**, and **reviews** (with reviewer
**profile pictures**) from **G2**, **Capterra** (`.com` and `.in`), and **Trustpilot** —
driven entirely from the command line, with **star / year / count filters** and
**automatic pagination**.

> ⚠️ **Use responsibly.** These sites' Terms of Service restrict automated access, and
> reviews contain personal data. Use this only for authorized research, throttle your
> requests, and prefer official APIs / licensed data where available. See
> [Legal & ethics](#legal--ethics).

---

## Table of contents
- [Features](#features)
- [Supported sites & anti-bot reality](#supported-sites--anti-bot-reality)
- [Project structure](#project-structure)
- [Installation](#installation)
- [Usage](#usage)
  - [Command-line parameters](#command-line-parameters)
  - [Examples](#examples)
- [Filtering reviews](#filtering-reviews)
- [Pagination](#pagination)
- [Output schema](#output-schema)
- [Proxies & DataDome (G2)](#proxies--datadome-g2)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Legal & ethics](#legal--ethics)

---

## Features

- **Three data types per site:** product/company profile, category listing, and reviews.
- **Reviewer profile pictures** (`reviewer_image`) wherever the site exposes them.
- **Filters:** by star rating (`--stars`), by year (`--year`), and by count (`--max-reviews`).
- **Automatic pagination:** categories fetch *all* pages (stop-on-empty); reviews paginate too.
- **Headless by default** for Cloudflare sites; **headful + proxy with auto-retry** for G2's DataDome.
- **Robust parsing:** prefers stable `schema.org` JSON-LD / `__NEXT_DATA__` over brittle CSS, with fallbacks.
- **Graceful errors:** anti-bot blocks return a clear `error` field instead of crashing.
- **Free G2 fallback:** scrape archived G2 pages from the Wayback Machine when you have no proxy.

---

## Supported sites & anti-bot reality

| Source (`--source`) | Site | Protection | Browser | Proxy needed? |
|---------------------|------|-----------|---------|---------------|
| `trustpilot` | trustpilot.com | Cloudflare | headless | No |
| `capterra` | capterra.com **and** capterra.in | Cloudflare | headless | No (residential helps at volume) |
| `g2` | g2.com (live) | **DataDome** | **headful** | **Yes — residential** |
| `g2-wayback` | web.archive.org snapshots of g2.com | none | n/a (HTTP) | No |

Notes:
- **G2 uses DataDome**, which blocks datacenter IPs and detects headless browsers. The live
  G2 scraper therefore runs **headful** and **retries with a fresh residential-proxy IP**
  on each attempt (DataDome clears only part of the time per IP).
- **`g2` with no `--proxy` automatically falls back to `g2-wayback`** (free, archived data,
  ~10 reviews per snapshot).
- **capterra.in** (India) has different markup than capterra.com and is auto-detected — its
  reviews live on the *product* page, and most reviewers have a monogram (no photo).

---

## Project structure

```
.
├── main.py                     # CLI entry point: arg parsing, routing, output
├── requirements.txt
├── src/
│   ├── load.py                 # browser page loader: waits out bot-challenges before parsing
│   ├── utils.py                # JSON-LD / __NEXT_DATA__ helpers, filters, date parsing
│   ├── scrape_trustpilot.py    # company / category / reviews  (@request → __NEXT_DATA__)
│   ├── scrape_capterra.py      # product / category / reviews  (.com + .in)
│   ├── scrape_g2.py            # product / category / reviews  (live, DataDome + proxy)
│   └── scrape_g2_wayback.py    # product / category / reviews  (Wayback Machine, free)
└── output/                     # generated JSON (git-ignored)
```

---

## Installation

Requires **Python 3.11+**.

```bash
git clone https://github.com/salmanbareesh/reviews-scraper.git
cd reviews-scraper

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
```

The first browser run downloads the anti-detect Chromium automatically.

> **G2 live needs a real display.** DataDome detects headless, so the live G2 scraper runs
> headful (a Chrome window opens). On a headless server, run under a virtual display
> (e.g. `xvfb-run`) or use `--source g2-wayback`.

---

## Usage

```bash
python main.py --source <SOURCE> --mode <MODE> --input <URL|slug|domain> [options]
```

### Command-line parameters

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--source` | ✅ | — | `g2`, `g2-wayback`, `capterra`, or `trustpilot` |
| `--mode` | ✅ | — | `product` (G2/Capterra) · `company` (Trustpilot) · `category` · `reviews` |
| `--input` | ✅ | — | URL, slug, domain, or category id. **Repeatable**, or comma-separated for multiple. |
| `--stars` | ❌ | — | Keep only these star ratings, comma-separated: `5` or `1,2`. Rounded to whole stars. |
| `--year` | ❌ | — | Keep only these years, comma-separated: `2026` or `2024,2025,2026`. |
| `--max-reviews` | ❌ | — | Stop after collecting this many (filtered) reviews. |
| `--max-pages` | ❌ | auto | Page cap. Omit → categories fetch **all** pages, reviews fetch **3**. Set a number to limit. |
| `--proxy` | ❌ | — | `http://user:pass@host:port`. **Required for live G2**; recommended for Capterra at volume. |

Output is written to `output/<source>_<mode>.json` as a JSON **array** (one object per `--input`).

### Examples

```bash
# --- Trustpilot (no proxy) ---
python main.py --source trustpilot --mode company  --input porkbun.com
python main.py --source trustpilot --mode reviews  --input porkbun.com --stars 1,2 --year 2026
python main.py --source trustpilot --mode category --input electronics_technology   # all pages

# --- Capterra (.com and .in, no proxy) ---
python main.py --source capterra --mode product  --input "https://www.capterra.com/p/186596/Notion/"
python main.py --source capterra --mode reviews  --input "https://www.capterra.in/software/119119/domo" --stars 1,2 --year 2025,2026
python main.py --source capterra --mode category --input "https://www.capterra.in/directory/32296/ipaas/software"

# --- G2 live (needs a residential proxy) ---
python main.py --source g2 --mode reviews  --input "https://www.g2.com/products/mulesoft-anypoint-platform/reviews" \
    --stars 1,2 --year 2025,2026 --proxy "http://USER:PASS@HOST:PORT"
python main.py --source g2 --mode category --input "https://www.g2.com/categories/ipaas" \
    --proxy "http://USER:PASS@HOST:PORT"

# --- G2 free (Wayback, no proxy) ---
python main.py --source g2-wayback --mode product --input notion
python main.py --source g2-wayback --mode reviews --input notion

# --- Multiple inputs at once ---
python main.py --source trustpilot --mode company --input porkbun.com,notion.so
```

---

## Filtering reviews

`--stars`, `--year`, and `--max-reviews` apply to `reviews` mode and are **AND-combined**.
Each `reviews` result echoes back the applied `filters`.

- **G2** additionally applies the star filter **server-side** (`filters[nps_score][]=N`),
  so low-star reviews are fetched directly instead of digging through positive ones.
- Ratings are rounded to whole stars (`4.6` → `5`); years are parsed from each review's date.

```bash
# Only 1- and 2-star reviews from 2025–2026, up to 50 of them:
python main.py --source g2 --mode reviews --input "<g2 product url>" \
    --stars 1,2 --year 2025,2026 --max-reviews 50 --proxy "http://USER:PASS@HOST:PORT"
```

---

## Pagination

- **Categories auto-paginate** through `?page=N` until a page returns no new products
  (deduped by product id/slug; safety cap 50 pages). Pass `--max-pages N` to limit.
- **Reviews paginate** too (default 3 pages; `--max-pages N` to go deeper). G2 reviews also
  respect `--max-reviews`.
- **G2 Wayback** reads a single archived snapshot (≈10 reviews) and does not paginate.

Each category/reviews result includes `pages_scraped` so you can see how deep it went.

---

## Output schema

All results are a JSON array; any element may instead carry an `error` string if that input
was blocked or not found.

### `product` / `company`
```jsonc
{
  "name", "url", "logo", "description",
  "rating", "review_count",
  "categories": [ ... ],
  // Trustpilot: "trust_score", "verification", "claimed", "contact", "address"
  // Capterra:   "price", "currency", "rating_breakdown"
  // G2:         "best_rating", "star_distribution"
}
```

### `category`
```jsonc
{ "category", "pages_scraped", "count",
  "products": [ { "name", "url", "slug"|"id", "rating"?, "review_count"? } ] }
```

### `reviews`
```jsonc
{
  "count", "pages_scraped"?, "filters": { "stars": [..], "years": [..] },
  "reviews": [
    {
      "title", "rating", "date", "body",
      "reviewer",                       // or "reviewer_name" (Trustpilot)
      "reviewer_image",                 // ← profile picture URL (null if none)
      // Trustpilot: reviewer_id, reviewer_profile_url, reviewer_verified,
      //             reviewer_country, reviewer_review_count, verified, likes, company_reply
      // Capterra.in: reviewer_role, reviewer_company, usage, pros, cons
      // G2: reviewer_url
    }
  ]
}
```

> Numeric fields are numbers on Trustpilot/Capterra/live-G2, but **strings** on
> `g2-wayback` (pulled from archived microdata). Cast if you need numerics.

---

## Proxies & DataDome (G2)

G2 is protected by **DataDome**:

- **Datacenter / clean IPs are blocked outright** — there is no free browser trick around an
  IP-reputation block.
- The live G2 scraper runs **headful** (headless is detected) and, because any single
  residential IP clears DataDome only part of the time, it **retries with a fresh
  rotating-proxy IP** on each attempt (`reuse_driver=False`, `max_retry=6`).

Pass your residential/mobile proxy with `--proxy`:

```bash
--proxy "http://USERNAME:PASSWORD@HOST:PORT"
```

**Never commit your proxy credentials.** Pass them on the command line or via your own
environment variable; nothing in this repo stores them.

No proxy? Use `--source g2-wayback` for free archived G2 data (point-in-time, ~10 reviews
per snapshot).

---

## How it works

- **Trustpilot** is a Next.js app: data lives in a `__NEXT_DATA__` JSON blob, parsed directly.
- **Capterra / G2** expose `schema.org` JSON-LD + microdata (`itemprop="review"`, etc.),
  which is more stable than CSS classes; CSS selectors are used as fallbacks.
- **`src/load.py`** navigates, then **waits for the bot-challenge to clear** (and for content
  to render) *before* parsing — the key to reliable headless scraping. It uses a plain
  `driver.get` + wait loop (not `google_get`, which can hang on some subpages).
- **`capterra.in`** is auto-detected (`_is_in`) and parsed with its own selectors; its reviews
  are embedded on the product page (`.review-card`), not at a `/reviews/` path.

---

## Troubleshooting

| Symptom | Cause / fix |
|--------|-------------|
| G2 returns `error: ...DataDome...` | No/invalid proxy, or the IP was flagged. Provide a residential `--proxy`; it auto-retries with fresh IPs. Or use `g2-wayback`. |
| `Just a moment…` / 0 results on Capterra/Trustpilot | Temporary Cloudflare rate-limit from rapid runs. Slow down; retry after a cooldown. |
| Browser hangs / repeated runs get slow | Leftover Chrome/chromedriver processes. Kill them: `taskkill /F /T /IM chrome.exe` (Windows). |
| `pip: No module named pip` | You're using a sandboxed Python. Use a real Python 3.11+ and the project `.venv`. |
| G2 review `date` is null | Handled via a date-regex fallback; update `extract_date` in `src/utils.py` if a new format appears. |

---

## Legal & ethics

Automated scraping may violate the Terms of Service of G2, Capterra, and Trustpilot, and
reviews contain personal data subject to privacy laws (GDPR/CCPA, etc.). This project is
provided for **authorized research and educational use only**. You are responsible for:

- Respecting each site's ToS and `robots.txt`,
- Throttling requests and avoiding load on the target,
- Handling any collected personal data lawfully,
- Preferring official APIs / licensed datasets where available.

The authors assume no liability for misuse.
