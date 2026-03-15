"""
Configuration for GeM Bid Scraper
"""

# ── URLs ──────────────────────────────────────────────────────────────────────
BASE_URL = "https://bidplus.gem.gov.in"
ALL_BIDS_PAGE = f"{BASE_URL}/all-bids"
ALL_BIDS_API = f"{BASE_URL}/all-bids-data"

# ── Scraper Settings ──────────────────────────────────────────────────────────
# Number of pages to scrape per run (each page = 10 bids)
# Set to 0 for unlimited (scrape all pages)
MAX_PAGES = 10

# Delay between API requests (seconds) — be respectful to the server
REQUEST_DELAY = 1.5

# Request timeout (seconds)
REQUEST_TIMEOUT = 30

# Maximum retries per request
MAX_RETRIES = 3

# ── Filter Settings ───────────────────────────────────────────────────────────
# Bid status: "ongoing_bids" or "closed_bids"
BID_STATUS = "ongoing_bids"

# Bid type: "all", "open_bid", "limited_bid", etc.
BID_TYPE = "all"

# Sort order: "Bid-End-Date-Oldest", "Bid-End-Date-Latest",
#             "Bid-Start-Date-Oldest", "Bid-Start-Date-Latest"
SORT_ORDER = "Bid-End-Date-Oldest"

# Search keyword (leave empty for all bids, minimum 3 characters if used)
SEARCH_KEYWORD = ""

# Search type: "fullText" or "exact"
SEARCH_TYPE = "fullText"

# ── Output Settings ───────────────────────────────────────────────────────────
# Output directory for scraped data
OUTPUT_DIR = "output"

# Output format: "json", "csv", or "both"
OUTPUT_FORMAT = "both"

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE = "scraper.log"
LOG_LEVEL = "INFO"

# ── Scheduler (optional) ─────────────────────────────────────────────────────
# Run scraper automatically every N hours (set to 0 to disable)
SCHEDULE_INTERVAL_HOURS = 0
