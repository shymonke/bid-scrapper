"""
Keyword Discovery & Filter Tool for Nilfisk/Industrial Cleaning Equipment Bids

Phase 1: Uses the GeM API search to find bids matching cleaning-related keywords
Phase 2: Analyzes the results to discover additional relevant keywords
Phase 3: Filters and ranks bids by relevance to Nilfisk dealer business
"""

import os
import re
import sys
import json
import time
import csv
from datetime import datetime
from collections import Counter

import requests
import config
from scraper import get_csrf_token, fetch_bids_page, extract_docs, parse_doc, setup_logging

log = setup_logging()

# ── KEYWORD CATEGORIES ────────────────────────────────────────────────────────
# These are organized by relevance to a Nilfisk industrial cleaning dealer

SEARCH_KEYWORDS = {
    # ── PRIMARY (exact product matches) ────────────────────────────────
    "primary": [
        "vacuum cleaner",
        "industrial vacuum",
        "wet dry vacuum",
        "dry vacuum",
        "wet vacuum",
        "nilfisk",
        "floor scrubber",
        "scrubber dryer",
        "sweeper machine",
        "sweeping machine",
        "ride on sweeper",
        "walk behind scrubber",
        "high pressure washer",
        "pressure washer",
        "floor cleaning machine",
        "cleaning machine",
        "cleaning equipment",
        "mechanized cleaning",
        "auto scrubber",
    ],

    # ── SECONDARY (broader cleaning / housekeeping) ────────────────────
    "secondary": [
        "housekeeping",
        "sanitation equipment",
        "floor cleaning",
        "carpet cleaning",
        "dust collector",
        "dust extraction",
        "industrial cleaning",
        "sweeper",
        "scrubber",
        "mop machine",
        "polishing machine",
        "burnishing machine",
        "road sweeper",
        "street sweeper",
    ],

    # ── TERTIARY (related supplies / services) ─────────────────────────
    "tertiary": [
        "cleaning supplies",
        "janitorial",
        "floor maintenance",
        "power washer",
        "steam cleaner",
        "upholstery cleaner",
    ],
}

# ── LOCAL FILTER KEYWORDS ─────────────────────────────────────────────────────
# Used for post-scrape local filtering (checked against items + items_full)

FILTER_KEYWORDS_HIGH = [
    # Direct product matches (highest relevance)
    r"vacuum\s*cleaner",
    r"industrial\s*vacuum",
    r"wet\s*(and|&|n)?\s*dry\s*vacuum",
    r"floor\s*scrub(ber|bing)",
    r"scrubber\s*dryer",
    r"auto\s*scrub(ber|bing)",
    r"ride[\s-]*on\s*sweep",
    r"walk[\s-]*behind\s*scrub",
    r"sweeping\s*machine",
    r"sweeper\s*machine",
    r"high\s*pressure\s*wash",
    r"pressure\s*wash",
    r"floor\s*cleaning\s*machine",
    r"cleaning\s*machine",
    r"cleaning\s*equipment",
    r"mechanized\s*cleaning",
    r"mechanised\s*cleaning",
    r"nilfisk",
]

FILTER_KEYWORDS_MEDIUM = [
    # Related products (medium relevance)
    r"(?<!\w)vacuum(?!\s*pump)(?!\s*oven)(?!\s*chamber)(?!\s*desiccator)(?!\s*tube)(?!\s*flask)(?!\s*filter)(?!\s*gauge)(?!\s*valve)(?!\s*system)(?!\s*furnace)(?!\s*dryer)(?!\s*circuit)",
    r"(?<!\w)sweeper(?!\s*arm)",
    r"(?<!\w)scrubber(?!\s*column)(?!\s*vessel)(?!\s*system)(?!\s*tower)(?!\s*unit)",
    r"housekeeping\s*(machine|equipment|material)",
    r"dust\s*collect(or|ing|ion)",
    r"dust\s*extract(or|ion|ing)",
    r"road\s*sweep",
    r"street\s*sweep",
    r"carpet\s*clean",
    r"floor\s*polish",
    r"floor\s*burnish",
    r"mop(ping)?\s*machine",
    r"sanitation\s*equipment",
    r"janitorial",
    r"steam\s*clean",
]

FILTER_KEYWORDS_LOW = [
    # Loose matches (might be relevant, needs human review)
    r"cleaning\s*service",
    r"floor\s*maintenance",
    r"power\s*wash",
    r"upholstery\s*clean",
    r"(?<!\w)floor\s*clean(?!\s*room)",
    r"industrial\s*clean",
]

# ── Negative keywords (exclude these even if other keywords match) ────────────
NEGATIVE_KEYWORDS = [
    r"vacuum\s*pump",
    r"vacuum\s*oven",
    r"vacuum\s*chamber",
    r"vacuum\s*desiccator",
    r"vacuum\s*tube",
    r"vacuum\s*flask",
    r"vacuum\s*filter\s*press",
    r"vacuum\s*gauge",
    r"vacuum\s*valve",
    r"vacuum\s*system",
    r"vacuum\s*furnace",
    r"vacuum\s*dryer",
    r"vacuum\s*circuit\s*breaker",
    r"vacuum\s*degass",
    r"vacuum\s*forming",
    r"vacuum\s*brazing",
    r"vacuum\s*depos",
    r"vacuum\s*evaporat",
    r"vacuum\s*pressure\s*swing",
    r"gas\s*scrubber",
    r"fume\s*scrubber",
    r"scrubber\s*column",
    r"scrubber\s*tower",
    r"mine\s*sweeper",
]


def score_bid(bid: dict) -> tuple[int, str, list[str]]:
    """
    Score a bid by relevance to Nilfisk dealer business.
    
    Returns:
        (score, tier, matched_keywords)
        score: 0-100 (higher = more relevant)
        tier: "HIGH", "MEDIUM", "LOW", "NONE"
        matched_keywords: list of keywords that matched
    """
    text = " ".join([
        str(bid.get("items", "")),
        str(bid.get("items_full", "")),
        str(bid.get("category", "")),
    ]).lower()

    # Check negative keywords first
    for neg_kw in NEGATIVE_KEYWORDS:
        if re.search(neg_kw, text, re.I):
            return (0, "EXCLUDED", [f"NEG: {neg_kw}"])

    score = 0
    matched = []

    # High relevance keywords (30 points each)
    for kw in FILTER_KEYWORDS_HIGH:
        if re.search(kw, text, re.I):
            score += 30
            matched.append(kw.replace(r"\s*", " ").replace(r"\s+", " "))

    # Medium relevance keywords (15 points each)
    for kw in FILTER_KEYWORDS_MEDIUM:
        if re.search(kw, text, re.I):
            score += 15
            matched.append(kw[:40])

    # Low relevance keywords (5 points each)
    for kw in FILTER_KEYWORDS_LOW:
        if re.search(kw, text, re.I):
            score += 5
            matched.append(kw[:40])

    # Bonus: quantity > 1 suggests bulk procurement
    qty = bid.get("quantity", 0)
    if isinstance(qty, (int, float)) and qty > 1:
        score += 5

    # Cap at 100
    score = min(score, 100)

    if score >= 30:
        tier = "HIGH"
    elif score >= 15:
        tier = "MEDIUM"
    elif score > 0:
        tier = "LOW"
    else:
        tier = "NONE"

    return (score, tier, matched)


def search_and_collect(session, csrf_token, keywords: list[str],
                       max_pages_per_keyword: int = 0) -> list[dict]:
    """
    Search for bids using multiple keywords via the API.
    Deduplicates results by bid_number.
    """
    all_bids = {}
    
    for i, keyword in enumerate(keywords):
        if len(keyword) < 3:
            log.info("Skipping keyword '%s' (too short, min 3 chars)", keyword)
            continue
            
        log.info("[SEARCH %d/%d] Searching for: '%s'", i+1, len(keywords), keyword)
        
        page = 1
        keyword_count = 0
        
        while True:
            if max_pages_per_keyword and page > max_pages_per_keyword:
                break
                
            data = fetch_bids_page(session, csrf_token, page,
                                   search=keyword, bid_status="ongoing_bids")
            
            if data is None or data.get("status") != 1:
                break
            
            docs, total = extract_docs(data)
            
            if page == 1:
                log.info("   Found %d total results for '%s'", total, keyword)
            
            if not docs:
                break
            
            for doc in docs:
                bid = parse_doc(doc)
                bid_num = bid.get("bid_number", "")
                if bid_num and bid_num not in all_bids:
                    bid["search_keyword"] = keyword
                    all_bids[bid_num] = bid
                    keyword_count += 1
            
            page += 1
            time.sleep(config.REQUEST_DELAY)
        
        log.info("   Added %d new unique bids from '%s'", keyword_count, keyword)
        time.sleep(0.5)  # Small pause between keyword searches
    
    return list(all_bids.values())


def analyze_keywords(bids: list[dict]) -> dict:
    """
    Analyze collected bids to discover common words/phrases in items.
    Helps identify new filter keywords you might want to add.
    """
    word_counter = Counter()
    bigram_counter = Counter()
    
    for bid in bids:
        text = str(bid.get("items_full", bid.get("items", ""))).lower()
        # Clean up
        text = re.sub(r"[^a-z0-9\s]", " ", text)
        words = text.split()
        
        for w in words:
            if len(w) > 3:  # Skip tiny words
                word_counter[w] += 1
        
        # Bigrams (two-word phrases)
        for j in range(len(words) - 1):
            if len(words[j]) > 2 and len(words[j+1]) > 2:
                bigram = f"{words[j]} {words[j+1]}"
                bigram_counter[bigram] += 1
    
    return {
        "top_words": word_counter.most_common(50),
        "top_bigrams": bigram_counter.most_common(30),
    }


def save_filtered_results(all_bids: list[dict], output_dir: str = "output"):
    """Filter, score, and save bids organized by relevance tier."""
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Score all bids
    scored_bids = []
    for bid in all_bids:
        score, tier, matched = score_bid(bid)
        bid_copy = bid.copy()
        bid_copy["relevance_score"] = score
        bid_copy["relevance_tier"] = tier
        bid_copy["matched_keywords"] = ", ".join(matched)
        scored_bids.append(bid_copy)
    
    # Sort by score (highest first)
    scored_bids.sort(key=lambda x: x["relevance_score"], reverse=True)
    
    # Separate by tier
    high = [b for b in scored_bids if b["relevance_tier"] == "HIGH"]
    medium = [b for b in scored_bids if b["relevance_tier"] == "MEDIUM"]
    low = [b for b in scored_bids if b["relevance_tier"] == "LOW"]
    excluded = [b for b in scored_bids if b["relevance_tier"] == "EXCLUDED"]
    relevant = [b for b in scored_bids if b["relevance_tier"] in ("HIGH", "MEDIUM")]
    
    # ── Save ALL filtered results as JSON ─────────────────────────────
    all_file = os.path.join(output_dir, f"filtered_all_{ts}.json")
    with open(all_file, "w", encoding="utf-8") as f:
        json.dump(scored_bids, f, indent=2, ensure_ascii=False)
    
    # ── Save relevant (HIGH + MEDIUM) as CSV ──────────────────────────
    if relevant:
        csv_file = os.path.join(output_dir, f"relevant_bids_{ts}.csv")
        fieldnames = [
            "relevance_tier", "relevance_score", "bid_number", "bid_url",
            "items", "category", "quantity", "ministry", "department",
            "start_date", "end_date", "matched_keywords"
        ]
        with open(csv_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(relevant)
        log.info("[SAVE] Relevant bids CSV: %s", csv_file)
    
    # ── Save HIGH tier separately for immediate action ────────────────
    if high:
        high_file = os.path.join(output_dir, f"high_priority_bids_{ts}.json")
        with open(high_file, "w", encoding="utf-8") as f:
            json.dump(high, f, indent=2, ensure_ascii=False)
        log.info("[SAVE] High priority bids: %s", high_file)
    
    # ── Print summary ─────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("  NILFISK BID FILTER RESULTS")
    print("=" * 70)
    print(f"  Total bids analyzed  : {len(scored_bids)}")
    print(f"  HIGH relevance       : {len(high)} bids")
    print(f"  MEDIUM relevance     : {len(medium)} bids")
    print(f"  LOW relevance        : {len(low)} bids")
    print(f"  EXCLUDED (wrong type): {len(excluded)} bids")
    print("=" * 70)
    
    if high:
        print("\n  --- HIGH PRIORITY BIDS (Act on these!) ---")
        for b in high[:20]:
            print(f"\n  [{b['relevance_score']:3d}] {b['bid_number']}")
            print(f"        Items   : {str(b['items'])[:90]}")
            print(f"        Qty     : {b['quantity']}")
            print(f"        Ministry: {b.get('ministry', 'N/A')}")
            print(f"        Dept    : {b.get('department', 'N/A')}")
            print(f"        End Date: {b['end_date']}")
            print(f"        URL     : {b['bid_url']}")
            print(f"        Matched : {b['matched_keywords']}")
    
    if medium:
        print(f"\n  --- MEDIUM PRIORITY BIDS ({len(medium)} bids, showing top 10) ---")
        for b in medium[:10]:
            print(f"\n  [{b['relevance_score']:3d}] {b['bid_number']}")
            print(f"        Items   : {str(b['items'])[:90]}")
            print(f"        Matched : {b['matched_keywords']}")
    
    print("\n" + "=" * 70)
    return scored_bids


def main():
    """Main execution flow."""
    print("=" * 70)
    print("  NILFISK BID SCRAPER + FILTER")
    print("  Industrial Vacuum Cleaners & Cleaning Equipment")
    print("=" * 70)
    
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
        log.error("Cannot proceed without CSRF token.")
        sys.exit(1)
    
    # Step 2: Search using PRIMARY keywords (most relevant)
    print("\n[Phase 1] Searching with PRIMARY keywords...")
    primary_bids = search_and_collect(
        session, csrf_token,
        SEARCH_KEYWORDS["primary"],
        max_pages_per_keyword=0  # Get ALL results per keyword
    )
    print(f"  Collected {len(primary_bids)} unique bids from primary search")
    
    # Refresh CSRF token if needed (it may expire after many requests)
    csrf_token = get_csrf_token(session) or csrf_token
    
    # Step 3: Search using SECONDARY keywords
    print("\n[Phase 2] Searching with SECONDARY keywords...")
    secondary_bids = search_and_collect(
        session, csrf_token,
        SEARCH_KEYWORDS["secondary"],
        max_pages_per_keyword=5  # Limit secondary to 5 pages each
    )
    print(f"  Collected {len(secondary_bids)} unique bids from secondary search")
    
    # Step 4: Merge and deduplicate
    all_bids_map = {}
    for bid in primary_bids + secondary_bids:
        bid_num = bid.get("bid_number", "")
        if bid_num:
            all_bids_map[bid_num] = bid
    
    all_bids = list(all_bids_map.values())
    print(f"\n[Phase 3] Total unique bids after merge: {len(all_bids)}")
    
    # Step 5: Keyword analysis
    print("\n[Phase 4] Analyzing keyword patterns...")
    analysis = analyze_keywords(all_bids)
    
    print("\n  Top words found in bid items:")
    for word, count in analysis["top_words"][:20]:
        print(f"    {word:30s} : {count:4d} occurrences")
    
    print("\n  Top phrases found:")
    for phrase, count in analysis["top_bigrams"][:15]:
        print(f"    {phrase:40s} : {count:4d} occurrences")
    
    # Step 6: Score and filter
    print("\n[Phase 5] Scoring and filtering bids...")
    scored = save_filtered_results(all_bids)
    
    # Save keyword analysis
    os.makedirs("output", exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    analysis_file = os.path.join("output", f"keyword_analysis_{ts}.json")
    with open(analysis_file, "w", encoding="utf-8") as f:
        json.dump({
            "top_words": analysis["top_words"],
            "top_bigrams": analysis["top_bigrams"],
        }, f, indent=2, ensure_ascii=False)
    print(f"\n[SAVE] Keyword analysis: {analysis_file}")
    
    print("\nDone! Check the output/ folder for results.")


if __name__ == "__main__":
    main()
