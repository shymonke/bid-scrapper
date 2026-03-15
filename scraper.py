"""
GeM Bid Scraper — Efficient API-based scraper for https://bidplus.gem.gov.in/
Optimized for low-resource devices like Raspberry Pi Zero 2W.

The API returns pure JSON (Solr-backed), so NO HTML parsing is needed for bid data.
Only BeautifulSoup is used as fallback for CSRF token extraction.

Usage:
    python scraper.py                          # Scrape with default config
    python scraper.py --pages 5                # Scrape 5 pages
    python scraper.py --search "laptop"        # Search for specific keyword
    python scraper.py --status closed_bids     # Scrape closed bids
    python scraper.py --schedule 6             # Run every 6 hours
"""

import os
import re
import sys
import csv
import json
import time
import logging
import argparse
from datetime import datetime
from typing import Optional

import requests

import config


# ── Logging Setup ─────────────────────────────────────────────────────────────

def setup_logging():
    """Configure logging to both file and console."""
    logger = logging.getLogger("gem_scraper")
    logger.setLevel(getattr(logging, config.LOG_LEVEL, logging.INFO))

    # Avoid duplicate handlers on re-import
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "[%(asctime)s] %(levelname)-8s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # File handler
    fh = logging.FileHandler(config.LOG_FILE, encoding="utf-8")
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    return logger


log = setup_logging()


# ── Bid Type Mapping ─────────────────────────────────────────────────────────

BID_TYPE_MAP = {
    0: "Open Bid",
    1: "Open Bid",
    2: "Limited Bid",
}

BID_STATUS_MAP = {
    0: "Draft",
    1: "Active/Ongoing",
    2: "Closed",
    3: "Cancelled",
    4: "Awarded",
}


# ── CSRF Token Extraction ────────────────────────────────────────────────────

def get_csrf_token(session: requests.Session) -> Optional[str]:
    """
    Fetch the all-bids page and extract the CSRF token.
    The token is embedded in inline JS as: csrf_bd_gem_nk': '<32-char hex>'
    It also appears in cookies as 'csrf_gem_cookie'.
    """
    log.info("Fetching CSRF token from %s", config.ALL_BIDS_PAGE)

    for attempt in range(1, config.MAX_RETRIES + 1):
        try:
            resp = session.get(
                config.ALL_BIDS_PAGE,
                timeout=config.REQUEST_TIMEOUT
            )
            resp.raise_for_status()

            # Method 1: Regex against page source (fastest, most reliable)
            match = re.search(
                r"csrf_bd_gem_nk['\"]?\s*[:=]\s*['\"]([a-f0-9]{32})['\"]",
                resp.text
            )
            if match:
                token = match.group(1)
                log.info("[OK] CSRF token acquired: %s...%s", token[:8], token[-4:])
                return token

            # Method 2: From cookies
            csrf_cookie = session.cookies.get("csrf_gem_cookie")
            if csrf_cookie:
                log.info("[OK] CSRF token from cookie: %s...%s",
                         csrf_cookie[:8], csrf_cookie[-4:])
                return csrf_cookie

            log.warning("Attempt %d: CSRF token not found in page", attempt)

        except requests.RequestException as e:
            log.warning("Attempt %d failed: %s", attempt, e)

        if attempt < config.MAX_RETRIES:
            wait = 2 ** attempt
            log.info("Retrying in %ds...", wait)
            time.sleep(wait)

    log.error("Failed to obtain CSRF token after %d attempts", config.MAX_RETRIES)
    return None


# ── Bid Data Fetching ─────────────────────────────────────────────────────────

def build_payload(page: int, search: str = "", search_type: str = "",
                  bid_status: str = "", bid_type: str = "",
                  sort: str = "") -> dict:
    """Build the POST payload for the bid API."""
    return {
        "page": page,
        "param": {
            "searchBid": search or config.SEARCH_KEYWORD,
            "searchType": search_type or config.SEARCH_TYPE,
        },
        "filter": {
            "bidStatusType": bid_status or config.BID_STATUS,
            "byType": bid_type or config.BID_TYPE,
            "highBidValue": "",
            "byEndDate": {"from": "", "to": ""},
            "sort": sort or config.SORT_ORDER,
        }
    }


def fetch_bids_page(session: requests.Session, csrf_token: str,
                    page: int, **kwargs) -> Optional[dict]:
    """Fetch a single page of bid data from the API."""
    payload = build_payload(page, **kwargs)

    form_data = {
        "payload": json.dumps(payload),
        "csrf_bd_gem_nk": csrf_token,
    }

    headers = {
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": config.ALL_BIDS_PAGE,
    }

    for attempt in range(1, config.MAX_RETRIES + 1):
        try:
            resp = session.post(
                config.ALL_BIDS_API,
                data=form_data,
                headers=headers,
                timeout=config.REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
            return data

        except requests.RequestException as e:
            log.warning("Page %d, attempt %d: %s", page, attempt, e)
        except json.JSONDecodeError as e:
            log.warning("Page %d: Invalid JSON: %s", page, e)

        if attempt < config.MAX_RETRIES:
            wait = 2 ** attempt
            time.sleep(wait)

    log.error("Failed to fetch page %d after %d attempts", page, config.MAX_RETRIES)
    return None


# ── Bid Parsing (Pure JSON — No HTML parsing needed!) ─────────────────────────

def extract_docs(api_response: dict) -> tuple[list[dict], int]:
    """
    Extract the docs array and total count from the API response.

    API response structure:
    {
      "status": 1,
      "code": 200,
      "message": "Bid result",
      "response": {
        "response": {
          "numFound": 50178,
          "start": 0,
          "docs": [ ... ]
        }
      }
    }
    """
    try:
        inner = api_response["response"]["response"]
        docs = inner.get("docs", [])
        total = inner.get("numFound", 0)
        return docs, total
    except (KeyError, TypeError):
        return [], 0


def safe_first(value, default=""):
    """Safely extract the first element from a Solr-style array field."""
    if isinstance(value, list) and value:
        return value[0]
    return value if value is not None else default


def parse_doc(doc: dict) -> dict:
    """
    Convert a single Solr document to a clean, flat bid record.

    Field mapping (Solr field → our field):
      b_bid_number                    → bid_number
      b_category_name                 → items (truncated summary)
      bd_category_name                → items_full (full comma-separated list)
      bbt_title                       → category
      b_total_quantity                → quantity
      b_bid_type                      → bid_type (numeric → label)
      b_status                        → status (numeric → label)
      final_start_date_sort           → start_date
      final_end_date_sort             → end_date
      ba_official_details_minName     → ministry
      ba_official_details_deptName    → department
      b_bid_to_ra                     → has_ra
      ba_is_single_packet             → is_single_packet
      b_eval_type                     → evaluation_type
      is_high_value                   → is_high_value
      b.b_created_by                  → created_by
    """
    bid_number = safe_first(doc.get("b_bid_number", []))
    bid_type_num = safe_first(doc.get("b_bid_type", [0]))
    status_num = safe_first(doc.get("b_status", [0]))

    return {
        "id": doc.get("id", ""),
        "bid_number": bid_number,
        "bid_url": f"{config.BASE_URL}/showbidDocument/{doc.get('id', '')}",
        "items": safe_first(doc.get("b_category_name", [])),
        "items_full": safe_first(doc.get("bd_category_name", [])),
        "category": safe_first(doc.get("bbt_title", []), "Custom/General"),
        "quantity": safe_first(doc.get("b_total_quantity", [0])),
        "bid_type": BID_TYPE_MAP.get(bid_type_num, f"Type-{bid_type_num}"),
        "status": BID_STATUS_MAP.get(status_num, f"Status-{status_num}"),
        "start_date": safe_first(doc.get("final_start_date_sort", [])),
        "end_date": safe_first(doc.get("final_end_date_sort", [])),
        "ministry": safe_first(doc.get("ba_official_details_minName", [])),
        "department": safe_first(doc.get("ba_official_details_deptName", [])),
        "has_ra": bool(safe_first(doc.get("b_bid_to_ra", [0]))),
        "is_single_packet": bool(safe_first(doc.get("ba_is_single_packet", [0]))),
        "evaluation_type": safe_first(doc.get("b_eval_type", [0])),
        "is_high_value": safe_first(doc.get("is_high_value", [False])),
        "is_custom_item": bool(safe_first(doc.get("b_is_custom_item", [0]))),
        "created_by": safe_first(doc.get("b.b_created_by", [])),
        "scraped_at": datetime.now().isoformat(),
    }


# ── Output Handlers ───────────────────────────────────────────────────────────

def ensure_output_dir():
    """Create output directory if it doesn't exist."""
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)


def save_json(bids: list[dict], filename: str = None) -> str:
    """Save bids to a JSON file."""
    ensure_output_dir()
    if not filename:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"bids_{ts}.json"

    filepath = os.path.join(config.OUTPUT_DIR, filename)

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(bids, f, indent=2, ensure_ascii=False)

    log.info("[SAVE] Saved %d bids to %s", len(bids), filepath)
    return filepath


def save_csv(bids: list[dict], filename: str = None) -> str:
    """Save bids to a CSV file."""
    ensure_output_dir()
    if not filename:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"bids_{ts}.csv"

    filepath = os.path.join(config.OUTPUT_DIR, filename)

    if not bids:
        log.warning("No bids to save to CSV")
        return ""

    # Use keys from first bid as fieldnames, preserving order
    fieldnames = list(bids[0].keys())

    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(bids)

    log.info("💾 Saved %d bids to %s", len(bids), filepath)
    return filepath


# ── Main Scraping Logic ──────────────────────────────────────────────────────

def scrape_bids(max_pages: int = None, **kwargs) -> list[dict]:
    """
    Main scraping function. Fetches bids page by page from the GeM API.
    Each page returns 10 bid records (Solr docs) as pure JSON.

    Args:
        max_pages: Maximum pages to scrape (None = use config, 0 = unlimited)
        **kwargs: Filter arguments (search, bid_status, sort, etc.)

    Returns:
        List of parsed bid dictionaries
    """
    if max_pages is None:
        max_pages = config.MAX_PAGES

    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
    })

    # Step 1: Get CSRF token
    csrf_token = get_csrf_token(session)
    if not csrf_token:
        log.error("Cannot proceed without CSRF token. Exiting.")
        return []

    all_bids = []
    page = 1
    total_available = None

    log.info("=" * 60)
    log.info(">> Starting bid scrape")
    log.info("   Max pages : %s", max_pages if max_pages else "unlimited")
    log.info("   Status    : %s", kwargs.get("bid_status", config.BID_STATUS))
    log.info("   Search    : %s", kwargs.get("search", config.SEARCH_KEYWORD) or "(none)")
    log.info("=" * 60)

    while True:
        # Check page limit
        if max_pages and page > max_pages:
            log.info("Reached page limit (%d). Stopping.", max_pages)
            break

        log.info("[PAGE] Fetching page %d...", page)
        data = fetch_bids_page(session, csrf_token, page, **kwargs)

        if data is None:
            log.error("Failed to fetch page %d. Stopping.", page)
            break

        # Check API status
        if data.get("status") != 1 or data.get("code") != 200:
            log.error("API error: status=%s, code=%s, message=%s",
                      data.get("status"), data.get("code"), data.get("message"))

            # CSRF token might have expired — try refreshing
            if page > 1:
                log.info("Attempting CSRF token refresh...")
                csrf_token = get_csrf_token(session)
                if csrf_token:
                    continue  # Retry same page with new token
            break

        # Extract docs from response
        docs, total = extract_docs(data)

        if page == 1 and total:
            total_available = total
            total_pages = (total + 9) // 10  # 10 docs per page
            log.info("[INFO] Total bids available: %s (%d pages)", f"{total:,}", total_pages)

        if not docs:
            log.info("No more bids. Done.")
            break

        # Parse each doc into a clean bid record
        for doc in docs:
            bid = parse_doc(doc)
            all_bids.append(bid)

        log.info("   [OK] Page %d: %d bids (total collected: %d)", page, len(docs), len(all_bids))

        # Check if we've gone past all available records
        if total_available and len(all_bids) >= total_available:
            log.info("All %d bids collected.", total_available)
            break

        page += 1
        time.sleep(config.REQUEST_DELAY)

    log.info("=" * 60)
    log.info("[DONE] Scraping complete. Total bids collected: %d", len(all_bids))
    log.info("=" * 60)

    return all_bids


# ── CLI ───────────────────────────────────────────────────────────────────────

def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="GeM Bid Scraper — Scrape government bids from bidplus.gem.gov.in",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scraper.py                          # Default scrape (10 pages)
  python scraper.py --pages 50               # Scrape 50 pages
  python scraper.py --pages 0                # Scrape ALL pages (50k+ bids)
  python scraper.py --search "computer"      # Search for computers
  python scraper.py --status closed_bids     # Get closed bids
  python scraper.py --format csv             # Output CSV only
  python scraper.py --schedule 6             # Auto-run every 6 hours
        """
    )

    parser.add_argument("--pages", type=int, default=None,
                        help="Max pages to scrape (0=unlimited, default=config)")
    parser.add_argument("--search", type=str, default="",
                        help="Search keyword (min 3 chars)")
    parser.add_argument("--status", type=str, default="",
                        choices=["ongoing_bids", "closed_bids"],
                        help="Bid status filter")
    parser.add_argument("--sort", type=str, default="",
                        help="Sort order")
    parser.add_argument("--format", type=str, default="",
                        choices=["json", "csv", "both"],
                        help="Output format (default=config)")
    parser.add_argument("--schedule", type=float, default=0,
                        help="Run every N hours (0=run once)")
    parser.add_argument("--output-dir", type=str, default="",
                        help="Output directory override")

    return parser.parse_args()


def run_once(args) -> list[dict]:
    """Execute a single scrape run."""
    if args.output_dir:
        config.OUTPUT_DIR = args.output_dir

    kwargs = {}
    if args.search:
        kwargs["search"] = args.search
    if args.status:
        kwargs["bid_status"] = args.status
    if args.sort:
        kwargs["sort"] = args.sort

    max_pages = args.pages if args.pages is not None else None
    if max_pages == 0:
        max_pages = None  # Unlimited

    bids = scrape_bids(max_pages=max_pages, **kwargs)

    if bids:
        output_format = args.format or config.OUTPUT_FORMAT
        if output_format in ("json", "both"):
            save_json(bids)
        if output_format in ("csv", "both"):
            save_csv(bids)
    else:
        log.warning("No bids were collected.")

    return bids


def main():
    """Entry point."""
    args = parse_args()

    if args.schedule and args.schedule > 0:
        try:
            import schedule as sched_lib
        except ImportError:
            log.error("Install 'schedule' package: pip install schedule")
            sys.exit(1)

        log.info("[SCHEDULE] Scheduling scraper to run every %.1f hours", args.schedule)
        sched_lib.every(args.schedule).hours.do(run_once, args)

        # Run immediately on first launch
        run_once(args)

        while True:
            sched_lib.run_pending()
            time.sleep(60)
    else:
        run_once(args)


if __name__ == "__main__":
    main()
