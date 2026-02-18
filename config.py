"""
config.py - Central configuration for the distressed property scraper.

WHY A CONFIG FILE?
Instead of scattering URLs, settings, and magic numbers throughout your code,
we put them all in one place. This way, if a website changes its URL or you
want to adjust how fast you scrape, you only change ONE file.

PYTHON CONCEPTS COVERED:
- Dictionaries: key-value storage (like a phone book)
- Constants: variables in ALL_CAPS that shouldn't change
- os.path: cross-platform file path handling
"""

import os  # 'os' module lets us work with file paths and directories

# =============================================================================
# PROJECT PATHS
# =============================================================================
# __file__ is a special Python variable that holds the path to THIS file.
# os.path.dirname() gets the folder containing this file.
# This way, paths work correctly no matter where you run the script from.

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "output")

# =============================================================================
# SCRAPING SETTINGS
# =============================================================================
# These control HOW we scrape. Being polite to servers is important:
# 1. It prevents you from getting IP-banned
# 2. It avoids overwhelming small government websites
# 3. It's the ethical thing to do

# Seconds to wait between each request to the same website
REQUEST_DELAY_MIN = 2  # At minimum, wait 2 seconds
REQUEST_DELAY_MAX = 5  # At maximum, wait 5 seconds (we pick randomly in this range)

# How many times to retry a failed request before giving up
MAX_RETRIES = 3

# How many seconds to wait for a page to load before timing out
REQUEST_TIMEOUT = 30

# =============================================================================
# ORANGE COUNTY, FL - FORECLOSURE DATA SOURCES
# =============================================================================
# Orange County Clerk of Courts provides foreclosure sale listings.
# These are PUBLIC RECORDS - accessing them is perfectly legal.
#
# The Clerk's office posts foreclosure sale dates and case information.
# We'll scrape the public-facing foreclosure sale calendar.

ORANGE_COUNTY = {
    # The Clerk of Courts' foreclosure sales search page
    "clerk_base_url": "https://www.myorangeclerk.com",
    "foreclosure_url": "https://www.myorangeclerk.com/Foreclosure-Sales",

    # Orange County Property Appraiser - for property details after we
    # find a foreclosure case (owner name, property address, value, etc.)
    "appraiser_base_url": "https://www.ocpafl.org",
    "appraiser_search_url": "https://www.ocpafl.org/Searches",

    # Orange County Tax Collector - for checking tax lien status
    "tax_collector_url": "https://www.octaxcol.com",

    # County FIPS code (Federal Information Processing Standards)
    # This is a unique ID the government assigns to every county
    "fips_code": "12095",
    "county_name": "Orange County",
    "state": "FL",
}

# =============================================================================
# HTTP REQUEST HEADERS
# =============================================================================
# When your browser visits a website, it sends "headers" - metadata about
# itself. If we don't send realistic headers, many websites will block us
# because they can tell we're a script, not a real person browsing.

DEFAULT_HEADERS = {
    # User-Agent tells the server what browser we're "using"
    # We'll rotate these with fake-useragent, but this is a fallback
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    # Accept tells the server what content types we understand
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/webp,*/*;q=0.8"
    ),
    # Tells the server we prefer English
    "Accept-Language": "en-US,en;q=0.9",
}

# =============================================================================
# CSV EXPORT SETTINGS
# =============================================================================
# Column names for our output CSV file.
# These are the data points that real estate investors care about.

CSV_COLUMNS = [
    "case_number",          # Court case ID (e.g., 2024-CA-001234)
    "property_address",     # Full street address of the property
    "city",
    "state",
    "zip_code",
    "owner_name",           # Current property owner
    "owner_mailing_address",  # Where the owner receives mail (may differ)
    "phone_number",         # Found via skip tracing
    "email",                # Found via email pattern generation + verification
    "distress_type",        # "foreclosure", "tax_lien", "pre_foreclosure"
    "sale_date",            # When the foreclosure sale is scheduled
    "amount_owed",          # How much is owed (mortgage balance, tax amount)
    "assessed_value",       # What the county thinks the property is worth
    "market_value",         # Estimated market value
    "equity_estimate",      # market_value - amount_owed (rough profit potential)
    "source_url",           # Where we found this data (for verification)
    "date_scraped",         # When we collected this data
]
