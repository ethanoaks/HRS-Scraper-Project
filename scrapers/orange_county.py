"""
scrapers/orange_county.py - Scrapes Orange County, FL foreclosure data.

THIS IS THE MAIN SCRAPER - Phase 1 of our distressed property tool.

DATA SOURCE (public records - legal to access):
  myorangeclerk.realforeclose.com - Foreclosure auction calendar

SITE STRUCTURE (as of Feb 2026):
  1. Splash page at /index.cfm with "AUCTION CALENDAR" button
  2. Calendar at /index.cfm?zaction=USER&zmethod=CALENDAR
     - Shows a monthly calendar; dates with auctions have class CALSELF
  3. Each auction date links to:
     /index.cfm?zaction=AUCTION&Zmethod=PREVIEW&AUCTIONDATE=MM/DD/YYYY
  4. Each listing is a div.AUCTION_ITEM containing div.AD_LBL / div.AD_DTA pairs:
     - Case #, Final Judgment Amount, Parcel ID, Property Address,
       Assessed Value, Plaintiff Max Bid
  5. Navigation between dates via "Previous Auction" / "Next Auction" links

PYTHON CONCEPTS COVERED:
- Selenium WebDriver: Automating a real browser
- BeautifulSoup: Parsing HTML to extract structured data
- Dictionaries: Storing each property's data as key-value pairs
- Regular Expressions: Pattern matching to extract case numbers, amounts, etc.
- Error handling with try/except/finally
"""

import re
import logging
import time
from datetime import datetime

from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import (
    TimeoutException,
    WebDriverException,
)

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ORANGE_COUNTY

logger = logging.getLogger(__name__)


def create_headless_browser():
    """
    Creates a Chrome browser that runs invisibly (no window pops up).

    Returns:
        A configured Chrome WebDriver instance, or None if Chrome isn't available
    """
    chrome_options = ChromeOptions()
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )

    try:
        driver = webdriver.Chrome(
            service=ChromeService(ChromeDriverManager().install()),
            options=chrome_options,
        )
        driver.implicitly_wait(10)
        logger.info("Chrome headless browser started successfully")
        return driver
    except WebDriverException as e:
        logger.warning(
            f"Chrome WebDriver not available: {e}\n"
            "Install ChromeDriver: pip install webdriver-manager"
        )
        return None


class OrangeCountyForeclosureScraper:
    """
    Scrapes foreclosure auction listings from Orange County, FL.

    WORKFLOW:
    1. Opens the auction calendar on realforeclose.com
    2. Finds all upcoming auction dates from the calendar grid
    3. For each date, loads the auction preview page
    4. Extracts property details from div.AUCTION_ITEM elements
    5. Returns a list of property dictionaries
    """

    def __init__(self):
        """Initialize the scraper with its target URLs."""
        self.base_url = "https://myorangeclerk.realforeclose.com"
        self.calendar_url = f"{self.base_url}/index.cfm?zaction=USER&zmethod=CALENDAR"
        self.results = []

    def scrape(self, max_pages=5):
        """
        Main entry point - orchestrates the full scraping process.

        Args:
            max_pages: Maximum number of auction date pages to scrape.

        Returns:
            list[dict]: A list of property dictionaries.
        """
        logger.info("=" * 60)
        logger.info("Starting Orange County Foreclosure Scraper")
        logger.info(f"Target: {self.base_url}")
        logger.info("=" * 60)

        driver = create_headless_browser()
        if driver is None:
            logger.error("Cannot scrape without a browser driver.")
            return []

        try:
            self._scrape_auction_calendar(driver, max_pages)
        except Exception as e:
            logger.error(f"Error during scraping: {e}")
        finally:
            driver.quit()
            logger.info("Browser closed")

        logger.info(f"Scraping complete. Found {len(self.results)} properties.")
        return self.results

    def _scrape_auction_calendar(self, driver, max_pages):
        """
        Navigates the auction calendar and scrapes listings for each date.

        The calendar page shows a monthly grid. Dates with scheduled auctions
        have the CSS class 'CALSELF'. We collect those dates and visit each
        auction preview page.

        Args:
            driver: Selenium WebDriver instance
            max_pages: How many auction dates to process
        """
        logger.info(f"Navigating to calendar: {self.calendar_url}")
        driver.get(self.calendar_url)

        try:
            WebDriverWait(driver, 20).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "div.CALSELF"))
            )
        except TimeoutException:
            logger.error("Calendar failed to load within 20 seconds")
            return

        time.sleep(2)

        # Find all calendar cells with auctions (class CALSELF)
        # Each has a CALNUM child with the day number
        auction_dates = self._get_auction_dates_from_calendar(driver)

        if not auction_dates:
            logger.warning("No auction dates found on calendar")
            return

        logger.info(f"Found {len(auction_dates)} auction dates on calendar")

        # Scrape each date's listings
        pages_scraped = 0
        for date_str in auction_dates:
            if pages_scraped >= max_pages:
                break

            url = (
                f"{self.base_url}/index.cfm?"
                f"zaction=AUCTION&Zmethod=PREVIEW&AUCTIONDATE={date_str}"
            )
            self._scrape_auction_date_page(driver, url, date_str)
            pages_scraped += 1
            time.sleep(2)  # Polite delay between pages

    def _get_auction_dates_from_calendar(self, driver):
        """
        Extracts auction dates from the calendar grid.

        Calendar cells with class 'CALSELF' contain scheduled auctions.
        The current month/year is shown in a div.CALDATE element.
        Each cell's day number is in a div.CALNUM child.

        Args:
            driver: Selenium WebDriver instance

        Returns:
            list[str]: Date strings in MM/DD/YYYY format
        """
        soup = BeautifulSoup(driver.page_source, "lxml")

        # Get current month and year from the calendar header
        cal_date = soup.find(class_="CALDATE")
        if not cal_date:
            logger.error("Could not find calendar date header")
            return []

        date_text = cal_date.get_text(strip=True)
        # Parse "February 2026" -> month=2, year=2026
        try:
            cal_dt = datetime.strptime(date_text, "%B %Y")
            month = cal_dt.month
            year = cal_dt.year
        except ValueError:
            logger.error(f"Could not parse calendar date: {date_text}")
            return []

        # Find all clickable date cells
        dates = []
        cal_cells = soup.find_all(class_="CALSELF")
        for cell in cal_cells:
            num_el = cell.find(class_="CALNUM")
            if num_el:
                day = num_el.get_text(strip=True)
                try:
                    date_str = f"{month:02d}/{int(day):02d}/{year}"
                    dates.append(date_str)
                except ValueError:
                    continue

        return dates

    def _scrape_auction_date_page(self, driver, url, date_str):
        """
        Scrapes all property listings from a single auction date page.

        Each page contains div.AUCTION_ITEM elements, each with:
        - AUCTION_STATS: auction status and start time
        - AUCTION_DETAILS: label/value pairs with property data

        Args:
            driver: Selenium WebDriver instance
            url: URL of the auction date page
            date_str: The auction date (MM/DD/YYYY) for logging
        """
        logger.info(f"Scraping auction date: {date_str}")

        try:
            driver.get(url)
            time.sleep(3)

            soup = BeautifulSoup(driver.page_source, "lxml")
            items = soup.find_all(class_="AUCTION_ITEM")

            if not items:
                logger.info(f"  No auction items found for {date_str}")
                return

            for item in items:
                property_data = self._parse_auction_item(item, url, date_str)
                if property_data:
                    self.results.append(property_data)

            logger.info(f"  Extracted {len(items)} listings for {date_str}")

        except Exception as e:
            logger.error(f"Error scraping {date_str}: {e}")

    def _parse_auction_item(self, item, source_url, sale_date):
        """
        Parses a single div.AUCTION_ITEM into a property dictionary.

        The item contains:
        - div.AUCTION_STATS with status labels (Auction Starts / Canceled, etc.)
        - div.AUCTION_DETAILS with div.AD_LBL / div.AD_DTA pairs

        Args:
            item: BeautifulSoup Tag for the AUCTION_ITEM div
            source_url: URL this data came from
            sale_date: The auction date string

        Returns:
            dict or None: Property data, or None if canceled/invalid
        """
        # Check auction status - skip canceled auctions
        stats = item.find(class_="AUCTION_STATS")
        if stats:
            status_text = stats.get_text(strip=True).lower()
            if "canceled" in status_text:
                logger.debug("Skipping canceled auction")
                return None

        # Extract label/value pairs from AUCTION_DETAILS
        details = item.find(class_="AUCTION_DETAILS")
        if not details:
            return None

        labels = details.find_all(class_="AD_LBL")
        values = details.find_all(class_="AD_DTA")

        # Build a dict of label -> value.
        # The address field spans two rows: the second row has an empty label
        # and contains the city/zip line. We merge it into the previous field.
        data = {}
        last_key = ""
        for lbl, val in zip(labels, values):
            key = lbl.get_text(strip=True).rstrip(":")
            value = val.get_text(strip=True)
            if key:
                data[key] = value
                last_key = key
            elif last_key and value:
                # Empty label = continuation of previous field (city/zip line)
                data[last_key] += "\n" + value

        case_number = data.get("Case #", "")
        if not case_number:
            return None

        # Skip timeshare foreclosures - they have no usable property data
        parcel_id = data.get("Parcel ID", "")
        if parcel_id.upper() == "TIMESHARE":
            logger.debug(f"Skipping timeshare: {case_number}")
            return None

        # Parse the address - contains "STREET\nCITY, ZIP"
        raw_address = data.get("Property Address", "")
        address, city, zip_code = self._parse_address(raw_address)

        amount = data.get("Final Judgment Amount", "")
        assessed = data.get("Assessed Value", "")

        return {
            "case_number": case_number,
            "parcel_id": parcel_id,
            "property_address": address,
            "city": city,
            "state": "FL",
            "zip_code": zip_code,
            "owner_name": "",
            "owner_mailing_address": "",
            "phone_number": "",
            "distress_type": "foreclosure",
            "sale_date": sale_date,
            "amount_owed": self._clean_currency(amount),
            "assessed_value": self._clean_currency(assessed),
            "market_value": "",
            "equity_estimate": "",
            "source_url": source_url,
            "date_scraped": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    # =========================================================================
    # HELPER METHODS
    # =========================================================================

    @staticmethod
    def _parse_address(raw_address):
        """
        Parses a raw address string into street, city, and zip.

        The address comes as "STREET\\nCITY, ZIP" (we insert the newline
        when merging the two AD_DTA elements).

        Args:
            raw_address: Raw address text, e.g. "7443 RADIANT CIR\\nORLANDO, 32810"

        Returns:
            tuple: (street_address, city, zip_code)
        """
        if not raw_address:
            return ("", "", "")

        # Split on newline - the site uses two rows for street and city/zip
        if "\n" in raw_address:
            parts = raw_address.split("\n", 1)
            street = parts[0].strip()
            city_zip = parts[1].strip()

            # Parse "ORLANDO, 32810" or "OCOEE, 34761"
            match = re.match(r"([A-Za-z ]+),\s*(\d{5})", city_zip)
            if match:
                city = match.group(1).strip().title()
                zip_code = match.group(2)
                return (street, city, zip_code)

            return (street, city_zip, "")

        # Fallback for single-line addresses
        zip_match = re.search(r"\b(3\d{4})\b", raw_address)
        zip_code = zip_match.group(1) if zip_match else ""
        return (raw_address.strip(), "", zip_code)

    @staticmethod
    def _clean_currency(amount_str):
        """
        Cleans a currency string into a plain number.

        Examples:
            "$250,000.00" -> "250000.00"
            "$1,234"      -> "1234"
            ""            -> ""
        """
        if not amount_str:
            return ""
        cleaned = re.sub(r"[^\d.]", "", amount_str)
        return cleaned

    @staticmethod
    def _extract_zip(text):
        """
        Extracts a 5-digit Florida ZIP code from text.
        """
        if not text:
            return ""
        match = re.search(r"\b(3\d{4})(?:-\d{4})?\b", text)
        return match.group(1) if match else ""


# =============================================================================
# STANDALONE EXECUTION
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    scraper = OrangeCountyForeclosureScraper()
    properties = scraper.scrape(max_pages=3)

    print(f"\n{'='*60}")
    print(f"Found {len(properties)} distressed properties")
    print(f"{'='*60}")

    for i, prop in enumerate(properties, 1):
        print(f"\n--- Property {i} ---")
        for key, value in prop.items():
            if value:
                print(f"  {key}: {value}")
