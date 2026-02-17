# Distressed Property Lead Generator

A free, Python-based tool for scraping foreclosure listings from Orange County, FL public records, enriching them with property details, and skip tracing for owner phone numbers.

**Phase 1**: Orange County, FL foreclosure listings from the Clerk of Courts.

## What It Does

1. **Scrapes** foreclosure auction listings from `myorangeclerk.realforeclose.com`
2. **Enriches** property data from the Orange County Property Appraiser (`ocpafl.org`)
3. **Skip traces** owner phone numbers using free public records (WhitePages, TruePeopleSearch)
4. **Exports** everything to a clean CSV file for use in your CRM or dialer

## Project Structure

```
HRS-Scraper-Project/
├── main.py                    # Run this - orchestrates the full pipeline
├── config.py                  # All settings and constants in one place
├── requirements.txt           # Python dependencies
├── scrapers/
│   ├── __init__.py
│   ├── orange_county.py       # Foreclosure scraper (Selenium + BeautifulSoup)
│   ├── property_enricher.py   # Property Appraiser data lookup
│   └── skip_tracer.py         # Free phone number lookup
├── utils/
│   ├── __init__.py
│   ├── http_client.py         # Polite HTTP client with retries + delays
│   └── csv_exporter.py        # CSV export with dedup and sorting
└── output/                    # CSV files are saved here
```

## Setup

### Prerequisites

- Python 3.8 or higher
- Google Chrome browser (for Selenium-based scraping)
- ChromeDriver matching your Chrome version

### Installation

```bash
# 1. Clone the repo
git clone <repo-url>
cd HRS-Scraper-Project

# 2. Create a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Install ChromeDriver (pick one method)

# Option A: via pip (easiest)
pip install webdriver-manager

# Option B: manual download
# Visit https://chromedriver.chromium.org/ and download the version
# matching your Chrome browser. Place it in your PATH.
```

## Usage

```bash
# Full pipeline: scrape + enrich + skip trace + export
python main.py

# Just scrape (fastest - no enrichment or skip tracing)
python main.py --scrape-only

# Scrape + enrich, but skip phone lookup (it's slow)
python main.py --no-skip-trace

# Scrape more pages (default is 5)
python main.py --max-pages 10

# Custom output filename
python main.py --output my_leads.csv

# Verbose output (shows debug messages)
python main.py -v
```

## Output

CSV files are saved to the `output/` directory with columns:

| Column | Description |
|--------|-------------|
| `case_number` | Court case ID (e.g., 2024-CA-001234) |
| `property_address` | Street address of the property |
| `city`, `state`, `zip_code` | Location details |
| `owner_name` | Current property owner |
| `owner_mailing_address` | Where the owner receives mail |
| `phone_number` | Found via skip tracing |
| `distress_type` | foreclosure, tax_lien, or pre_foreclosure |
| `sale_date` | Scheduled foreclosure sale date |
| `amount_owed` | Judgment amount or tax balance |
| `assessed_value` | County assessed value |
| `market_value` | Estimated market value |
| `equity_estimate` | market_value - amount_owed |
| `source_url` | Where the data was found |
| `date_scraped` | When the data was collected |

## How It Works (for learning Python)

Each file is heavily commented to teach Python fundamentals:

- **`config.py`** - Constants, dictionaries, file paths
- **`utils/http_client.py`** - Classes, decorators, exception handling
- **`scrapers/orange_county.py`** - Selenium, BeautifulSoup, regex, web scraping patterns
- **`scrapers/skip_tracer.py`** - String parsing, multiple search strategies, fallback patterns
- **`utils/csv_exporter.py`** - File I/O, the csv module, pandas basics
- **`main.py`** - argparse CLI, logging, main function orchestration

## Data Sources

All data comes from **public records** that are freely accessible:

| Source | URL | Data |
|--------|-----|------|
| Clerk of Courts | myorangeclerk.realforeclose.com | Foreclosure auction listings |
| Property Appraiser | ocpafl.org | Property details, assessed values |
| Comptroller | occompt.com | Official records, lis pendens |
| WhitePages | whitepages.com | Phone directory lookups |
| TruePeopleSearch | truepeoplesearch.com | Public records aggregation |

## Troubleshooting

**"Chrome WebDriver not available"**
- Install ChromeDriver: `pip install webdriver-manager`
- Or download from https://chromedriver.chromium.org/
- Make sure your Chrome browser version matches ChromeDriver

**"No properties found"**
- The website structure may have changed (websites update frequently)
- No auctions may be currently scheduled
- Try running with `-v` flag for debug output
- Check if the site is accessible in your regular browser first

**"403 Forbidden" errors**
- The website may be blocking automated requests
- Try increasing delays in `config.py` (`REQUEST_DELAY_MIN` / `REQUEST_DELAY_MAX`)
- Some sites require Selenium (a real browser) instead of plain HTTP requests

## Extending to Other Counties

To add a new Florida county:

1. Add the county's URLs to `config.py`
2. Create a new scraper in `scrapers/` (copy `orange_county.py` as a template)
3. Most FL counties use `realforeclose.com` with a county-specific subdomain
4. Update `main.py` to call your new scraper

## Legal Notes

- All data accessed is from **public records** (court filings, property records, phone directories)
- Foreclosure filings, property assessments, and lis pendens are public under Florida law
- This tool respects rate limits and adds delays between requests
- Always comply with each website's Terms of Service
- This tool is for **lead generation** purposes - always follow TCPA regulations when contacting property owners
