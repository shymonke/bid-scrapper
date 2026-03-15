# 🏛️ GeM Bid Scraper

Efficient API-based scraper for **[bidplus.gem.gov.in](https://bidplus.gem.gov.in/)** — the Government e-Marketplace bid portal.

Designed to run on **low-resource devices** like the **Raspberry Pi Zero 2W** (512MB RAM, quad-core ARM Cortex-A53).

## ✨ Features

- **Direct API scraping** — no browser/Selenium needed (~20-50KB per request)
- **Automatic CSRF token handling** — extracts fresh token each run
- **JSON + CSV output** — structured data ready for analysis
- **Configurable filters** — bid status, type, keywords, date ranges
- **Built-in rate limiting** — respectful to server (configurable delay)
- **Retry logic** — handles transient failures gracefully
- **Scheduled mode** — auto-run every N hours (great for Pi cron jobs)
- **CLI interface** — easy to use from terminal

## 🚀 Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Run the Scraper

```bash
# Default: scrape 10 pages of ongoing bids
python scraper.py

# Scrape 50 pages
python scraper.py --pages 50

# Scrape ALL available bids (be patient!)
python scraper.py --pages 0

# Search for specific items
python scraper.py --search "laptop"
python scraper.py --search "furniture"

# Get closed bids
python scraper.py --status closed_bids

# Output only CSV
python scraper.py --format csv

# Run automatically every 6 hours
python scraper.py --schedule 6
```

### 3. Check Output

Results are saved in the `output/` directory:
- `bids_YYYYMMDD_HHMMSS.json` — full structured data
- `bids_YYYYMMDD_HHMMSS.csv` — spreadsheet-friendly format

## ⚙️ Configuration

Edit `config.py` to customize:

| Setting | Default | Description |
|---------|---------|-------------|
| `MAX_PAGES` | `10` | Pages per run (10 bids/page) |
| `REQUEST_DELAY` | `1.5` | Seconds between requests |
| `BID_STATUS` | `ongoing_bids` | `ongoing_bids` or `closed_bids` |
| `BID_TYPE` | `all` | Filter by bid type |
| `SORT_ORDER` | `Bid-End-Date-Oldest` | Sort order |
| `OUTPUT_FORMAT` | `both` | `json`, `csv`, or `both` |

## 🍓 Running on Raspberry Pi Zero 2W

### Is it possible? **YES — absolutely!**

The scraper is specifically designed for this:

| Requirement | Pi Zero 2W Has | Scraper Needs |
|-------------|----------------|---------------|
| CPU | Quad-core 1GHz ARM | ✅ Minimal (HTTP + JSON parsing) |
| RAM | 512MB | ✅ ~30-50MB typical usage |
| Storage | MicroSD | ✅ ~10MB install + output |
| Network | WiFi 2.4GHz | ✅ ~20-50KB per API call |
| Python | 3.9+ available | ✅ Uses stdlib + 2 packages |

### Pi Setup Steps

```bash
# 1. Update system
sudo apt update && sudo apt upgrade -y

# 2. Install Python (usually pre-installed on Raspberry Pi OS)
sudo apt install python3 python3-pip -y

# 3. Clone or copy project
# (scp, git clone, or USB transfer)

# 4. Install dependencies
pip3 install -r requirements.txt

# 5. Run
python3 scraper.py

# 6. (Optional) Set up as a cron job
crontab -e
# Add: 0 */6 * * * cd /home/pi/bid-scraper && python3 scraper.py >> cron.log 2>&1
```

### Pi Performance Tips

- **Use `--pages 5-10`** per run to keep memory low
- **Set `REQUEST_DELAY` to 2-3** seconds to avoid overwhelming the Pi's WiFi
- **Use JSON output only** (`--format json`) — CSV writing is slightly slower
- **Run headless** — no desktop environment needed
- **Use a cron job** instead of `--schedule` to avoid keeping Python running 24/7

## 📊 Output Format

### JSON Example

```json
[
  {
    "bid_number": "GEM/2026/B/7154071",
    "bid_url": "https://bidplus.gem.gov.in/showbidDocument/...",
    "items": "Desktop Computer (different configurations as per demand)",
    "quantity": "150",
    "department": "Ministry of Electronics and Information Technology",
    "start_date": "17-Feb-2026 03:00 PM",
    "end_date": "24-Feb-2026 03:00 PM",
    "bid_value": "1500000",
    "bid_type": "Open Bid",
    "has_ra": true,
    "has_corrigendum": false,
    "scraped_at": "2026-02-17T23:35:00"
  }
]
```

## 🏗️ Architecture

```
scraper.py          → Main script (CSRF extraction + API calls + JSON parsing)
config.py           → All configuration in one place
requirements.txt    → Minimal dependencies (requests + bs4 + schedule)
output/             → Scraped data (auto-created)
scraper.log         → Execution logs
```

### How It Works

1. **GET** `https://bidplus.gem.gov.in/all-bids` → extract CSRF token from inline JS
2. **POST** `https://bidplus.gem.gov.in/all-bids-data` with token + filters → receive **pure JSON** (Solr-backed)
3. Parse the JSON docs array directly → extract structured fields (bid number, items, ministry, dates, etc.)
4. Save to JSON/CSV
5. Repeat for next page with rate limiting

> **No browser automation AND no HTML parsing needed!** The API returns structured Solr JSON documents directly. This makes it 10-100x faster and lighter than Selenium/Playwright approaches, and even lighter than typical web scrapers.

## ⚠️ Disclaimer

This tool is for **educational and research purposes**. Please:
- Respect the website's terms of service
- Use reasonable rate limits (don't flood the server)
- Do not use scraped data for unauthorized commercial purposes
- GeM is a government portal — be responsible

## 📄 License

MIT
