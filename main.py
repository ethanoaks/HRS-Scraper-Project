#!/usr/bin/env python3
"""
main.py - The main orchestrator for the Distressed Property Scraper.

This is the script you actually RUN. It coordinates all the pieces:
1. Scrapes foreclosure listings from Orange County, FL
2. Enriches them with property details from the Property Appraiser
3. Finds owner email addresses via pattern generation + verification
4. Skip traces to find owner phone numbers
5. Exports everything to a CSV file

USAGE:
    # Run with default settings (scrape + enrich + skip trace + export)
    python main.py

    # Scrape only (no enrichment or skip tracing)
    python main.py --scrape-only

    # Skip the skip tracing step (it's slow)
    python main.py --no-skip-trace

    # Set maximum pages to scrape
    python main.py --max-pages 10

    # Use a custom output filename
    python main.py --output my_leads.csv

PYTHON CONCEPTS COVERED:
- argparse: Building a command-line interface (CLI)
- Logging configuration: Setting up multi-level logging
- Main function pattern: Organizing code flow
- Exception handling: Graceful error recovery
- The __name__ == "__main__" guard
"""

import argparse   # Python's built-in CLI argument parser
import logging    # For recording what happens during execution
import sys        # For accessing system-level functions (like exit codes)
import os

# Add project root to Python path so our imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scrapers.orange_county import OrangeCountyForeclosureScraper
from scrapers.property_enricher import PropertyEnricher
from scrapers.email_finder import EmailFinder
from scrapers.skip_tracer import SkipTracer
from utils.csv_exporter import export_to_csv, export_with_pandas, print_summary


def setup_logging(verbose=False):
    """
    Configures Python's logging system.

    WHAT IS LOGGING?
    Instead of using print() statements everywhere (which you'd have to
    remove later), logging lets you categorize messages by severity:
    - DEBUG:   Detailed info for diagnosing problems
    - INFO:    Confirmation that things are working
    - WARNING: Something unexpected but not breaking
    - ERROR:   Something failed

    You can then control which levels are shown. During development, you
    might show DEBUG. In production, you'd only show WARNING and above.

    Args:
        verbose: If True, show DEBUG messages. If False, show INFO and above.
    """
    level = logging.DEBUG if verbose else logging.INFO

    # Configure the root logger
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            # StreamHandler outputs to the console (stdout)
            logging.StreamHandler(sys.stdout),
        ],
    )

    # Quiet down noisy libraries (they log a LOT at DEBUG level)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("selenium").setLevel(logging.WARNING)


def parse_arguments():
    """
    Parses command-line arguments.

    WHAT IS argparse?
    argparse is Python's built-in library for building command-line interfaces.
    It automatically:
    - Parses sys.argv (the arguments you typed after 'python main.py')
    - Validates argument types
    - Generates --help text
    - Shows errors for invalid usage

    Returns:
        argparse.Namespace: An object with attributes for each argument.
                           Access them like: args.max_pages, args.verbose, etc.
    """
    # ArgumentParser is the main class. 'description' appears in --help output.
    parser = argparse.ArgumentParser(
        description=(
            "Distressed Property Lead Generator - "
            "Scrapes foreclosure data from Orange County, FL public records"
        ),
        # RawDescriptionHelpFormatter preserves newlines in help text
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                      # Full pipeline: scrape + enrich + email + skip trace + export
  python main.py --scrape-only        # Just scrape, no enrichment or contact finding
  python main.py --no-skip-trace      # Skip phone lookup (email still runs)
  python main.py --no-email           # Skip email finder
  python main.py --max-pages 10       # Scrape more pages (default: 5)
  python main.py -v                   # Verbose output (shows DEBUG messages)
  python main.py --output leads.csv   # Custom output filename
        """,
    )

    # add_argument() defines each flag/option your CLI accepts
    # '--flag' means it's optional (positional args don't have --)
    # 'action="store_true"' means: if the flag is present, set to True

    parser.add_argument(
        "--scrape-only",
        action="store_true",
        help="Only scrape listings; skip enrichment and skip tracing",
    )

    parser.add_argument(
        "--no-skip-trace",
        action="store_true",
        help="Skip the phone number lookup step (it's slow)",
    )

    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="Skip the property enrichment step",
    )

    parser.add_argument(
        "--no-email",
        action="store_true",
        help="Skip the email finder step",
    )

    parser.add_argument(
        "--max-pages",
        type=int,         # Automatically converts the arg to an integer
        default=5,
        help="Maximum number of auction date pages to scrape (default: 5)",
    )

    parser.add_argument(
        "--output", "-o",
        type=str,
        default=None,
        help="Output CSV filename (default: auto-generated with date)",
    )

    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show detailed debug output",
    )

    # parse_args() processes sys.argv and returns the results
    return parser.parse_args()


def main():
    """
    Main function - orchestrates the entire scraping pipeline.

    PIPELINE:
    1. SCRAPE:  Get foreclosure listings from public records
    2. ENRICH:  Add property details (address, value) from appraiser
    3. EMAIL:   Find owner emails via pattern generation + verification
    4. TRACE:   Find phone numbers via skip tracing
    5. EXPORT:  Save everything to CSV

    Each step is optional and can be skipped via command-line flags.
    """
    args = parse_arguments()
    setup_logging(verbose=args.verbose)

    logger = logging.getLogger("main")

    # Print a banner so the user knows what's happening
    print("\n" + "=" * 60)
    print("  DISTRESSED PROPERTY LEAD GENERATOR")
    print("  Orange County, FL - Foreclosure Listings")
    print("=" * 60)

    properties = []

    # =========================================================================
    # STEP 1: SCRAPE foreclosure listings
    # =========================================================================
    print("\n[Step 1/5] Scraping foreclosure listings...")
    logger.info("Starting scraping phase...")

    try:
        scraper = OrangeCountyForeclosureScraper()
        properties = scraper.scrape(max_pages=args.max_pages)
    except Exception as e:
        logger.error(f"Scraping failed: {e}")
        print(f"\nError during scraping: {e}")
        print("This is expected if ChromeDriver is not installed.")
        print("See README.md for setup instructions.")

    if not properties:
        print("\nNo properties found from scraping.")
        print("\nPossible reasons:")
        print("  1. ChromeDriver is not installed (needed for JavaScript sites)")
        print("  2. The website structure has changed")
        print("  3. No auctions are currently scheduled")
        print("\nTo install ChromeDriver:")
        print("  pip install webdriver-manager")
        print("  # or download from: https://chromedriver.chromium.org/")
        print("\nYou can also manually download foreclosure data as CSV")
        print("and place it in the output/ directory.")
        return

    print(f"  Found {len(properties)} foreclosure listings")

    # =========================================================================
    # STEP 2: ENRICH with property appraiser data
    # =========================================================================
    if not args.scrape_only and not args.no_enrich:
        print("\n[Step 2/5] Enriching with property details...")
        try:
            enricher = PropertyEnricher()
            properties = enricher.enrich_properties(properties)
            enricher.close()
        except Exception as e:
            logger.error(f"Enrichment failed: {e}")
            print(f"  Warning: Enrichment failed ({e}). Continuing without it.")
    else:
        print("\n[Step 2/5] Skipping enrichment (--scrape-only or --no-enrich)")

    # =========================================================================
    # STEP 3: FIND EMAIL ADDRESSES
    # =========================================================================
    if not args.scrape_only and not args.no_email:
        print("\n[Step 3/5] Finding email addresses...")
        print("  (Generating likely emails + verifying with Gravatar/SMTP)")
        try:
            email_finder = EmailFinder()
            properties = email_finder.find_all(properties)
        except Exception as e:
            logger.error(f"Email finding failed: {e}")
            print(f"  Warning: Email finder failed ({e}). Continuing without it.")
    else:
        print("\n[Step 3/5] Skipping email finder (--scrape-only or --no-email)")

    # =========================================================================
    # STEP 4: SKIP TRACE for phone numbers
    # =========================================================================
    if not args.scrape_only and not args.no_skip_trace:
        print("\n[Step 4/5] Skip tracing for phone numbers...")
        print("  (This may be slow - searching free public records...)")
        try:
            tracer = SkipTracer()
            properties = tracer.trace_all(properties)
            tracer.close()
        except Exception as e:
            logger.error(f"Skip tracing failed: {e}")
            print(f"  Warning: Skip tracing failed ({e}). Continuing without it.")
    else:
        print("\n[Step 4/5] Skipping skip trace (--scrape-only or --no-skip-trace)")

    # =========================================================================
    # STEP 5: EXPORT to CSV
    # =========================================================================
    print("\n[Step 5/5] Exporting to CSV...")

    try:
        # Try pandas export first (more features), fall back to basic csv
        filepath = export_with_pandas(properties, filename=args.output)
    except Exception:
        filepath = export_to_csv(properties, filename=args.output)

    if filepath:
        print(f"\n  CSV saved to: {filepath}")

    # Print a nice summary
    print_summary(properties)

    # Calculate equity for properties where we have enough data
    _calculate_equity(properties)

    print("\n" + "=" * 60)
    print("  DONE! Check the output/ directory for your CSV file.")
    print("=" * 60 + "\n")


def _calculate_equity(properties):
    """
    Calculates estimated equity for properties with market value and amount owed.

    EQUITY = Market Value - Amount Owed

    This is a ROUGH estimate. Actual equity depends on:
    - Additional liens (second mortgages, mechanic's liens, HOA liens)
    - Property condition (may need major repairs)
    - Market conditions (the appraiser's value may be outdated)

    As a rule of thumb, real estate investors look for at least 30%
    equity to ensure a profitable deal after accounting for costs.

    Args:
        properties: list[dict] - The property data (modified in place)
    """
    for prop in properties:
        market = prop.get("market_value", "")
        owed = prop.get("amount_owed", "")

        if market and owed:
            try:
                market_val = float(market)
                owed_val = float(owed)
                equity = market_val - owed_val
                prop["equity_estimate"] = str(int(equity))
            except ValueError:
                pass


# =============================================================================
# THE "MAIN GUARD"
# =============================================================================
# This is THE most important Python pattern for scripts.
#
# When Python runs a file, it sets a special variable called __name__:
# - If the file is run directly (python main.py), __name__ == "__main__"
# - If the file is imported by another file, __name__ == "main" (the module name)
#
# This guard means main() only runs when you execute this file directly,
# NOT when another file imports something from it.

if __name__ == "__main__":
    main()
