"""Unified review-site scraper built on Botasaurus.

Scrapes PRODUCTS/COMPANIES, CATEGORIES, and REVIEWS from G2, Capterra, and
Trustpilot, with command-line input parameters.

Examples
--------
  # Trustpilot company profile
  python main.py --source trustpilot --mode company --input porkbun.com

  # Trustpilot category listing (first 3 pages)
  python main.py --source trustpilot --mode category --input electronics_technology --max-pages 3

  # Trustpilot reviews (first 5 pages)
  python main.py --source trustpilot --mode reviews --input porkbun.com --max-pages 5

  # G2 product
  python main.py --source g2 --mode product --input notion

  # G2 category
  python main.py --source g2 --mode category --input crm --max-pages 2

  # G2 reviews
  python main.py --source g2 --mode reviews --input "https://www.g2.com/products/slack/reviews" --max-pages 3

  # Capterra product
  python main.py --source capterra --mode product --input "https://www.capterra.com/p/186596/Notion/"

  # Capterra reviews through a proxy
  python main.py --source capterra --mode reviews --input "https://www.capterra.com/p/186596/Notion/" \
      --max-pages 4 --proxy "http://user:pass@host:port"

Multiple inputs: pass --input several times, or comma-separate them.
Output is written to output/<source>_<mode>.json (Botasaurus default folder).
"""
import argparse
import json
import os

from src import scrape_trustpilot, scrape_g2, scrape_capterra, scrape_g2_wayback

# (source, mode) -> scraper function
SCRAPERS = {
    # Trustpilot uses "company"; G2/Capterra use "product" (both accepted everywhere).
    ("trustpilot", "company"): scrape_trustpilot.scrape_trustpilot_company,
    ("trustpilot", "product"): scrape_trustpilot.scrape_trustpilot_company,
    ("trustpilot", "category"): scrape_trustpilot.scrape_trustpilot_category,
    ("trustpilot", "reviews"): scrape_trustpilot.scrape_trustpilot_reviews,

    # Live G2 (DataDome) — only viable with a residential proxy.
    ("g2", "product"): scrape_g2.scrape_g2_product,
    ("g2", "category"): scrape_g2.scrape_g2_category,
    ("g2", "reviews"): scrape_g2.scrape_g2_reviews,

    # G2 via Wayback Machine — free, no proxy, no DataDome (point-in-time data).
    ("g2-wayback", "product"): scrape_g2_wayback.scrape_g2_product_wayback,
    ("g2-wayback", "category"): scrape_g2_wayback.scrape_g2_category_wayback,
    ("g2-wayback", "reviews"): scrape_g2_wayback.scrape_g2_reviews_wayback,

    ("capterra", "product"): scrape_capterra.scrape_capterra_product,
    ("capterra", "category"): scrape_capterra.scrape_capterra_category,
    ("capterra", "reviews"): scrape_capterra.scrape_capterra_reviews,
}


def build_arg_parser():
    p = argparse.ArgumentParser(
        description="Scrape products/companies, categories and reviews from "
                    "G2, Capterra and Trustpilot.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--source", required=True,
                   choices=["g2", "g2-wayback", "capterra", "trustpilot"],
                   help="Which site to scrape. Use 'g2' for live (needs --proxy, "
                        "DataDome) or 'g2-wayback' for free archived data.")
    p.add_argument("--mode", required=True,
                   choices=["product", "company", "category", "reviews"],
                   help="What to scrape. Trustpilot accepts 'company'; "
                        "G2/Capterra use 'product'.")
    p.add_argument("--input", required=True, action="append",
                   help="URL, slug, domain or category id. Repeatable, "
                        "or comma-separate multiple values.")
    p.add_argument("--max-pages", type=int, default=None,
                   help="Max pages for category/reviews. Omit to auto-paginate: "
                        "categories fetch ALL pages (until empty), reviews fetch 3.")
    p.add_argument("--stars", default=None,
                   help="Filter reviews by star rating. Comma-separated, e.g. "
                        "'5' or '4,5'. Ratings are rounded to whole stars.")
    p.add_argument("--year", default=None,
                   help="Filter reviews by year. Comma-separated, e.g. "
                        "'2026' or '2024,2025,2026'.")
    p.add_argument("--max-reviews", type=int, default=None,
                   help="Stop after collecting this many (filtered) reviews.")
    p.add_argument("--proxy", default=None,
                   help="Proxy URL, e.g. http://user:pass@host:port "
                        "(recommended for G2/Capterra).")
    return p


def expand_inputs(raw_inputs):
    """Flatten repeated and comma-separated --input values."""
    inputs = []
    for chunk in raw_inputs:
        inputs.extend(part.strip() for part in chunk.split(",") if part.strip())
    return inputs


def main():
    args = build_arg_parser().parse_args()

    # Live G2 (DataDome) is unusable without a residential proxy — auto-route to
    # the free Wayback Machine path instead.
    if args.source == "g2" and not args.proxy:
        print("Note: live G2 is DataDome-protected and needs --proxy; "
              "falling back to 'g2-wayback' (free archived data).")
        args.source = "g2-wayback"

    scraper = SCRAPERS.get((args.source, args.mode))
    if scraper is None:
        raise SystemExit(f"Unsupported combination: {args.source} / {args.mode}")

    inputs = expand_inputs(args.input)
    # Botasaurus passes each list item to the task as `data`.
    payload = [
        {"input": value, "max_pages": args.max_pages, "proxy": args.proxy,
         "stars": args.stars, "years": args.year, "max_reviews": args.max_reviews}
        for value in inputs
    ]

    print(f"Scraping {args.source} ({args.mode}) for {len(payload)} input(s)...")
    results = scraper(payload)

    # Botasaurus returns None for an input whose retries were all exhausted
    # (e.g. DataDome never cleared). Surface that as a clean error object.
    if not isinstance(results, list):
        results = [results]
    results = [
        r if r is not None else
        {"input": payload[i]["input"], "error": "All retries failed (anti-bot block not cleared)."}
        for i, r in enumerate(results)
    ]

    os.makedirs("output", exist_ok=True)
    out_path = os.path.join("output", f"{args.source}_{args.mode}.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)

    print(f"Done. {len(results)} result(s) written to {out_path}")


if __name__ == "__main__":
    main()
