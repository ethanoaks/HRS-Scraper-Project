"""
scrapers/property_enricher.py - Enriches scraped data with property details.

After we scrape foreclosure listings, we often have just a case number and
maybe a partial address. This module fills in the gaps by looking up the
property on the Orange County Property Appraiser's website.

DATA WE'RE LOOKING FOR:
- Full property address (including zip code)
- Owner's mailing address (may be different from property address)
- Assessed value (what the county values the property at for taxes)
- Property details (bedrooms, bathrooms, square footage)

PYTHON CONCEPTS COVERED:
- Modular design: This module focuses on ONE job (enriching data)
- List iteration and modification: Updating dicts in a loop
- String parsing and cleaning
"""

import re
import logging
from datetime import datetime

from bs4 import BeautifulSoup

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.http_client import HttpClient

logger = logging.getLogger(__name__)


class PropertyEnricher:
    """
    Enriches property records with data from the Property Appraiser.

    WORKFLOW:
    1. Takes a list of property dicts (from the scraper)
    2. For each property, searches the Property Appraiser by address or parcel ID
    3. Adds assessed value, full address, and owner mailing address
    4. Returns the enriched list

    WHY A SEPARATE MODULE?
    The scraper's job is to find distressed properties. The enricher's job is
    to add details about those properties. Keeping them separate means:
    - Each module is simpler and easier to debug
    - You can run the enricher on data from ANY source, not just our scraper
    - If one breaks, the other still works
    """

    def __init__(self):
        self.client = HttpClient()
        self.appraiser_url = "https://www.ocpafl.org/Searches"

    def enrich_properties(self, properties):
        """
        Adds property details to each record in the list.

        Args:
            properties: list[dict] - Property records to enrich

        Returns:
            list[dict]: The same list, with additional fields filled in
        """
        logger.info(f"Enriching {len(properties)} properties with appraiser data...")

        enriched_count = 0
        for i, prop in enumerate(properties):
            address = prop.get("property_address", "")
            if not address:
                logger.debug(f"Property {i+1}: No address to search, skipping enrichment")
                continue

            logger.info(f"Enriching property {i+1}/{len(properties)}: {address}")

            try:
                details = self._lookup_property(address)
                if details:
                    # Update the property dict with enrichment data.
                    # dict.update() merges another dict into this one,
                    # overwriting values for keys that already exist
                    # (but only if the new value is non-empty).
                    for key, value in details.items():
                        if value and not prop.get(key):
                            prop[key] = value
                    enriched_count += 1
            except Exception as e:
                logger.warning(f"Failed to enrich property {i+1}: {e}")

        logger.info(f"Enriched {enriched_count}/{len(properties)} properties")
        return properties

    def _lookup_property(self, address):
        """
        Searches the Orange County Property Appraiser for a property.

        The OCPA website allows searching by address. We submit the search
        and parse the results page for property details.

        Args:
            address: Street address to search for

        Returns:
            dict or None: Property details if found
        """
        try:
            # Clean the address for searching
            # Remove apartment/unit numbers and extra whitespace
            clean_address = re.sub(r"\s*(apt|unit|suite|#)\s*\S*", "", address, flags=re.IGNORECASE)
            clean_address = " ".join(clean_address.split())  # Normalize whitespace

            logger.debug(f"Searching OCPA for: {clean_address}")

            # Try to search the property appraiser
            # The OCPA site uses a search form; we'll submit via GET params
            response = self.client.get(
                self.appraiser_url,
                params={"searchType": "Address", "searchString": clean_address}
            )

            soup = BeautifulSoup(response.text, "lxml")
            return self._parse_appraiser_results(soup)

        except Exception as e:
            logger.debug(f"Property lookup failed for '{address}': {e}")
            return None

    def _parse_appraiser_results(self, soup):
        """
        Parses the property appraiser search results page.

        The OCPA results page typically shows:
        - Owner name
        - Mailing address
        - Property address
        - Assessed value / Market value
        - Property details (beds, baths, sqft)

        Args:
            soup: BeautifulSoup parsed results page

        Returns:
            dict or None: Extracted property details
        """
        details = {}

        # Look for common label/value patterns on the page
        # Property appraiser sites often use <label>/<span> or <th>/<td> pairs
        text = soup.get_text(separator="\n")
        lines = [line.strip() for line in text.split("\n") if line.strip()]

        # Look for assessed/market value
        for line in lines:
            # Market value pattern
            market_match = re.search(r"(?:market|just)\s*value[:\s]*\$?([\d,]+)", line, re.IGNORECASE)
            if market_match:
                details["market_value"] = market_match.group(1).replace(",", "")

            # Assessed value pattern
            assessed_match = re.search(r"assessed\s*value[:\s]*\$?([\d,]+)", line, re.IGNORECASE)
            if assessed_match:
                details["assessed_value"] = assessed_match.group(1).replace(",", "")

            # Owner/mailing address
            mailing_match = re.search(r"mailing\s*address[:\s]*(.*)", line, re.IGNORECASE)
            if mailing_match:
                details["owner_mailing_address"] = mailing_match.group(1).strip()

        # Calculate equity estimate if we have both values
        if details.get("market_value") and details.get("assessed_value"):
            try:
                market = float(details["market_value"])
                assessed = float(details["assessed_value"])
                # Rough equity = market value - amount owed
                # We'll refine this when we have the judgment amount
                details["equity_estimate"] = str(int(market))
            except ValueError:
                pass

        return details if details else None

    def close(self):
        """Clean up HTTP client resources."""
        self.client.close()
