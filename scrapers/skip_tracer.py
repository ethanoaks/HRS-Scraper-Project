"""
scrapers/skip_tracer.py - Free skip tracing to find phone numbers.

WHAT IS SKIP TRACING?
"Skip tracing" is the process of finding someone's contact information
(phone number, email, current address) using publicly available data.
The name comes from the phrase "to skip town" - it was originally used
to track down people who skipped out on bail or debts.

In real estate investing, skip tracing is used to contact property owners
directly to discuss purchasing their distressed property.

FREE METHODS WE USE:
1. White Pages / public phone directories
2. TruePeopleSearch (aggregates public records)
3. FastPeopleSearch (another public records aggregator)

IMPORTANT LEGAL NOTE:
All data we access is from public records. We do NOT:
- Access private databases
- Hack or circumvent any security
- Violate any computer fraud laws
- Scrape sites that prohibit it in their robots.txt

PYTHON CONCEPTS COVERED:
- Multiple search strategies with fallbacks
- String similarity matching (fuzzy matching)
- Generator functions (yield)
- Exception handling patterns
"""

import re
import logging
from urllib.parse import quote_plus  # URL-encodes strings for search queries

from bs4 import BeautifulSoup

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.http_client import HttpClient

logger = logging.getLogger(__name__)


class SkipTracer:
    """
    Attempts to find phone numbers for property owners using free public sources.

    IMPORTANT REALITY CHECK:
    Free skip tracing has a low hit rate (maybe 10-30% of lookups succeed).
    Paid services like BatchSkipTracing ($0.10-0.15/record) are much more
    reliable. This module is a free starting point that demonstrates the
    concept and catches the easy wins.

    WORKFLOW:
    1. Takes an owner name and city/state
    2. Searches free public records sites
    3. Extracts phone numbers from results
    4. Returns the best match (or empty string if not found)
    """

    def __init__(self):
        self.client = HttpClient()

    def find_phone(self, owner_name, city="Orlando", state="FL"):
        """
        Attempts to find a phone number for a person.

        We try multiple free sources in order, stopping at the first success.
        This is called the "chain of responsibility" pattern.

        Args:
            owner_name: Full name of the person (e.g., "John Smith")
            city: City where the person lives
            state: State abbreviation

        Returns:
            str: Phone number if found, empty string otherwise
        """
        if not owner_name:
            return ""

        # Clean the name: remove business suffixes, LLC, etc.
        # We can only skip trace individuals, not businesses
        if self._is_business_name(owner_name):
            logger.debug(f"'{owner_name}' appears to be a business, skipping")
            return ""

        # Parse the name into first and last
        first_name, last_name = self._parse_name(owner_name)
        if not first_name or not last_name:
            logger.debug(f"Could not parse name: '{owner_name}'")
            return ""

        logger.info(f"Skip tracing: {first_name} {last_name}, {city}, {state}")

        # Try each source in order
        # The 'or' operator short-circuits: if the first call returns a
        # non-empty string, the second call is never made.
        phone = (
            self._search_whitepages(first_name, last_name, city, state)
            or self._search_truepeoplesearch(first_name, last_name, city, state)
            or self._search_fastpeoplesearch(first_name, last_name, city, state)
        )

        if phone:
            logger.info(f"Found phone for {owner_name}: {phone}")
        else:
            logger.debug(f"No phone found for {owner_name}")

        return phone

    def trace_all(self, properties):
        """
        Runs skip tracing on a list of property records.

        Args:
            properties: list[dict] with 'owner_name', 'city', 'state' fields

        Returns:
            list[dict]: Same list with 'phone_number' field filled where possible
        """
        total = len(properties)
        found = 0

        logger.info(f"Starting skip trace for {total} properties...")

        for i, prop in enumerate(properties):
            name = prop.get("owner_name", "")
            city = prop.get("city", "Orlando")
            state = prop.get("state", "FL")

            if prop.get("phone_number"):
                logger.debug(f"Property {i+1}: Already has phone, skipping")
                continue

            phone = self.find_phone(name, city, state)
            if phone:
                prop["phone_number"] = phone
                found += 1

            # Progress update every 10 records
            if (i + 1) % 10 == 0:
                logger.info(f"Progress: {i+1}/{total} traced, {found} phones found")

        logger.info(f"Skip trace complete: found {found}/{total} phone numbers")
        return properties

    def _search_whitepages(self, first, last, city, state):
        """
        Searches WhitePages for a phone number.

        WhitePages is an online phone directory. The free version shows
        partial results; we extract what we can.

        Args:
            first: First name
            last: Last name
            city: City name
            state: State abbreviation

        Returns:
            str: Phone number if found, empty string otherwise
        """
        try:
            # Build the search URL
            # quote_plus() encodes spaces as '+' for URLs
            # "John Smith" -> "John+Smith"
            url = (
                f"https://www.whitepages.com/name/"
                f"{quote_plus(first)}-{quote_plus(last)}/"
                f"{quote_plus(city)}-{state}"
            )

            response = self.client.get(url)
            soup = BeautifulSoup(response.text, "lxml")

            # WhitePages shows phone numbers in specific elements
            # Look for phone number patterns in the page
            return self._extract_phone_from_page(soup)

        except Exception as e:
            logger.debug(f"WhitePages search failed: {e}")
            return ""

    def _search_truepeoplesearch(self, first, last, city, state):
        """
        Searches TruePeopleSearch for a phone number.

        TruePeopleSearch aggregates public records and often shows phone
        numbers for free (many other sites require payment).

        Returns:
            str: Phone number if found, empty string otherwise
        """
        try:
            url = (
                f"https://www.truepeoplesearch.com/results?"
                f"name={quote_plus(first)}%20{quote_plus(last)}"
                f"&citystatezip={quote_plus(city)}%20{state}"
            )

            response = self.client.get(url)
            soup = BeautifulSoup(response.text, "lxml")
            return self._extract_phone_from_page(soup)

        except Exception as e:
            logger.debug(f"TruePeopleSearch failed: {e}")
            return ""

    def _search_fastpeoplesearch(self, first, last, city, state):
        """
        Searches FastPeopleSearch for a phone number.

        Returns:
            str: Phone number if found, empty string otherwise
        """
        try:
            url = (
                f"https://www.fastpeoplesearch.com/name/"
                f"{quote_plus(first)}-{quote_plus(last)}_"
                f"{quote_plus(city)}-{state}"
            )

            response = self.client.get(url)
            soup = BeautifulSoup(response.text, "lxml")
            return self._extract_phone_from_page(soup)

        except Exception as e:
            logger.debug(f"FastPeopleSearch failed: {e}")
            return ""

    def _extract_phone_from_page(self, soup):
        """
        Extracts phone numbers from a parsed HTML page.

        PHONE NUMBER PATTERNS:
        US phone numbers come in many formats:
        - (407) 555-1234
        - 407-555-1234
        - 407.555.1234
        - 4075551234
        - +1 (407) 555-1234

        Our regex handles all of these.

        Args:
            soup: BeautifulSoup parsed page

        Returns:
            str: First valid phone number found, or empty string
        """
        # Get all text from the page
        text = soup.get_text()

        # First, try to find phone numbers in dedicated HTML elements
        # Many people-search sites use specific classes for phone data
        phone_selectors = [
            "a[href^='tel:']",       # Links that dial a phone number
            ".phone", ".phone-number", ".tel",
            "[itemprop='telephone']",  # Schema.org structured data
        ]

        for selector in phone_selectors:
            elements = soup.select(selector)
            for el in elements:
                phone = el.get_text(strip=True)
                # Also check href for tel: links
                if el.get("href", "").startswith("tel:"):
                    phone = el["href"].replace("tel:", "").strip()
                cleaned = self._clean_phone(phone)
                if cleaned:
                    return cleaned

        # Fallback: regex search through all page text
        # This regex matches common US phone number formats
        phone_pattern = re.compile(
            r"""
            (?:                     # Optional country code
                \+?1[-.\s]?         # +1 or 1 followed by separator
            )?
            (?:                     # Area code
                \(?\d{3}\)?         # 3 digits, optionally in parentheses
                [-.\s]?             # Optional separator
            )
            \d{3}                   # Exchange (3 digits)
            [-.\s]?                 # Optional separator
            \d{4}                   # Subscriber number (4 digits)
            """,
            re.VERBOSE  # VERBOSE flag lets us add comments in the regex
        )

        matches = phone_pattern.findall(text)
        for match in matches:
            cleaned = self._clean_phone(match)
            if cleaned:
                return cleaned

        return ""

    @staticmethod
    def _clean_phone(phone_str):
        """
        Cleans and validates a phone number string.

        Takes messy input like "(407) 555-1234" and returns "4075551234".
        Returns empty string if the number isn't valid (wrong digit count,
        starts with 0 or 1, etc.)

        Args:
            phone_str: Raw phone number string

        Returns:
            str: Cleaned 10-digit phone number, or empty string if invalid
        """
        if not phone_str:
            return ""

        # Remove everything except digits
        digits = re.sub(r"\D", "", phone_str)

        # Remove leading country code (1)
        if len(digits) == 11 and digits[0] == "1":
            digits = digits[1:]

        # US phone numbers are exactly 10 digits
        if len(digits) != 10:
            return ""

        # Area code can't start with 0 or 1
        if digits[0] in ("0", "1"):
            return ""

        # Format nicely: (407) 555-1234
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"

    @staticmethod
    def _is_business_name(name):
        """
        Checks if a name is likely a business rather than a person.

        Business names can't be skip-traced the same way as people.
        We look for common business indicators.

        Args:
            name: The name to check

        Returns:
            bool: True if this looks like a business name
        """
        # Common business suffixes and keywords
        business_indicators = [
            "llc", "inc", "corp", "ltd", "l.l.c", "l.p.",
            "trust", "bank", "mortgage", "association", "assoc",
            "holdings", "properties", "investments", "capital",
            "federal", "national", "ventures", "group",
            "fannie mae", "freddie mac", "hud",
            "secretary of", "department of", "county of",
        ]

        name_lower = name.lower()
        return any(indicator in name_lower for indicator in business_indicators)

    @staticmethod
    def _parse_name(full_name):
        """
        Splits a full name into first and last name.

        OCPA provides names in "LAST FIRST MIDDLE" format, e.g.:
        - "Rivera Angie M" -> ("Angie", "Rivera")
        - "Hollingsworth Terry\\n Hollingsworth Karen" -> ("Terry", "Hollingsworth")
        - "Williams Reginald V Sr" -> ("Reginald", "Williams")
        - "Cruz Marta De Oliveira" -> ("Marta", "Cruz")

        For multi-owner names (separated by newline), we use the first owner.

        Args:
            full_name: The full name string

        Returns:
            tuple: (first_name, last_name)
        """
        if not full_name:
            return ("", "")

        # For multi-owner names, use the first person listed
        name = full_name.split("\n")[0].strip()

        # Remove common suffixes
        name = re.sub(r"\b(Jr|Sr|II|III|IV|Estate)\b\.?", "", name, flags=re.IGNORECASE)
        name = name.strip(" ,.")

        # Handle "Last, First" format
        if "," in name:
            parts = [p.strip() for p in name.split(",")]
            if len(parts) >= 2:
                return (parts[1].split()[0].title(), parts[0].title())

        # Split on whitespace - OCPA uses "LAST FIRST MIDDLE" format
        parts = name.split()

        if len(parts) == 0:
            return ("", "")
        elif len(parts) == 1:
            return (parts[0].title(), "")
        elif len(parts) == 2:
            # "Rivera Angie" -> first=Angie, last=Rivera
            return (parts[1].title(), parts[0].title())
        else:
            # "Rivera Angie M" or "Cruz Marta De Oliveira"
            # Last name is first word, first name is second word
            return (parts[1].title(), parts[0].title())

    def close(self):
        """Clean up HTTP client resources."""
        self.client.close()
