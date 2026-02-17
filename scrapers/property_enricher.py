"""
scrapers/property_enricher.py - Enriches scraped data with property details.

After we scrape foreclosure listings, we have case numbers, addresses, and
judgment amounts, but no owner names. This module looks up each property
on the Orange County Property Appraiser (OCPA) website using the parcel ID
to fill in:
- Owner name(s)
- Mailing address
- Market value (current year)

The OCPA site renders data via JavaScript, so we use Selenium to load
the page and then parse the rendered HTML with BeautifulSoup.
"""

import re
import logging
import time

from bs4 import BeautifulSoup

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logger = logging.getLogger(__name__)


class PropertyEnricher:
    """
    Enriches property records with owner/value data from the OCPA website.

    Uses the parcel ID from the auction listing to look up:
    https://ocpaweb.ocpafl.org/parcelsearch/Parcel%20ID/{parcel_id}

    The page renders via JavaScript, so we reuse a Selenium browser session
    and parse the resulting HTML.
    """

    def __init__(self):
        from scrapers.orange_county import create_headless_browser
        self.driver = create_headless_browser()
        self.base_url = "https://ocpaweb.ocpafl.org/parcelsearch/Parcel%20ID"

    def enrich_properties(self, properties):
        """
        Adds owner name, mailing address, and market value to each property.

        Args:
            properties: list[dict] - Property records with 'parcel_id' field

        Returns:
            list[dict]: The same list with additional fields filled in
        """
        if not self.driver:
            logger.error("No browser available for enrichment")
            return properties

        logger.info(f"Enriching {len(properties)} properties with OCPA data...")

        enriched_count = 0
        for i, prop in enumerate(properties):
            parcel_id = prop.get("parcel_id", "")
            if not parcel_id:
                logger.debug(f"Property {i+1}: No parcel ID, skipping enrichment")
                continue

            logger.info(f"Enriching property {i+1}/{len(properties)}: parcel {parcel_id}")

            try:
                details = self._lookup_parcel(parcel_id)
                if details:
                    for key, value in details.items():
                        if value and not prop.get(key):
                            prop[key] = value
                    enriched_count += 1
            except Exception as e:
                logger.warning(f"Failed to enrich property {i+1}: {e}")

            # Polite delay between lookups
            time.sleep(2)

        logger.info(f"Enriched {enriched_count}/{len(properties)} properties")
        return properties

    def _lookup_parcel(self, parcel_id):
        """
        Looks up a parcel on the OCPA website and extracts owner/value data.

        The OCPA parcel page contains:
        - A summary table with Owner, Address, Homestead, Parcel ID
        - A detail section with Name(s), Physical Street Address, Mailing Address
        - A tax year values table with Market Value and Assessed Value

        Args:
            parcel_id: The parcel ID string (e.g., "322306100601190")

        Returns:
            dict or None: Extracted property details
        """
        url = f"{self.base_url}/{parcel_id}"
        self.driver.get(url)
        time.sleep(5)  # Wait for JS to render

        soup = BeautifulSoup(self.driver.page_source, "lxml")
        details = {}

        # --- Extract owner name ---
        # Found in span.multiLine under a "Name(s):" label
        name_label = soup.find("span", class_="small-bold-label", string=re.compile(r"Name\(s\)"))
        if name_label:
            name_span = name_label.find_next("span", class_="multiLine")
            if name_span:
                details["owner_name"] = name_span.get_text(strip=True).title()

        # --- Extract mailing address ---
        # Found under "Mailing Address On File:" label
        mail_label = soup.find("span", class_="small-bold-label", string=re.compile(r"Mailing Address"))
        if mail_label:
            mail_span = mail_label.find_next("span")
            if mail_span:
                details["owner_mailing_address"] = mail_span.get_text(strip=True)

        # --- Extract market value from the tax year values table ---
        # The table has columns: Tax Year Values, Land, Building(s), Feature(s),
        # Market Value, %, Assessed Value, %
        # We want the most recent year's Market Value
        tables = soup.find_all("table", class_=re.compile(r"table"))
        for table in tables:
            headers = [th.get_text(strip=True) for th in table.find_all("th")]
            if "Market Value" in headers:
                mv_idx = headers.index("Market Value")
                # Find the first data row with actual cell values
                for row in table.find_all("tr"):
                    cells = [td.get_text(strip=True) for td in row.find_all("td")]
                    if len(cells) >= mv_idx + 1 and cells[0].isdigit():
                        market_val = re.sub(r"[^\d.]", "", cells[mv_idx])
                        if market_val:
                            details["market_value"] = market_val
                        break
                break

        if details:
            logger.info(f"  Found: owner={details.get('owner_name', 'N/A')}, "
                        f"market_value=${details.get('market_value', 'N/A')}")

        return details if details else None

    def close(self):
        """Clean up browser resources."""
        if self.driver:
            self.driver.quit()
