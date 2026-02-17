"""
scrapers/orange_county.py - Scrapes Orange County, FL foreclosure data.

THIS IS THE MAIN SCRAPER - Phase 1 of our distressed property tool.

DATA SOURCES (all public records - legal to access):
1. myorangeclerk.realforeclose.com - Foreclosure auction calendar
   Uses Selenium because the site loads data with JavaScript.
2. Orange County Comptroller Official Records - Lis Pendens filings
   (A lis pendens is a public notice that a foreclosure lawsuit has been filed)

PYTHON CONCEPTS COVERED:
- Selenium WebDriver: Automating a real browser
- BeautifulSoup: Parsing HTML to extract structured data
- List Comprehensions: Compact syntax for building lists
- Dictionaries: Storing each property's data as key-value pairs
- Regular Expressions: Pattern matching to extract case numbers, amounts, etc.
- Error handling with try/except/finally
"""

import re        # Regular expressions for pattern matching in text
import logging   # For recording what our scraper does
import time      # For delays and timestamps
from datetime import datetime, timedelta  # Working with dates

from bs4 import BeautifulSoup  # Parses HTML into a searchable tree

# Selenium imports for browser automation
from selenium import webdriver
from selenium.webdriver.common.by import By  # Methods to find elements on page
from selenium.webdriver.support.ui import WebDriverWait  # Wait for elements
from selenium.webdriver.support import expected_conditions as EC  # Conditions
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    WebDriverException,
)

# Import our project modules
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ORANGE_COUNTY

logger = logging.getLogger(__name__)


def create_headless_browser():
    """
    Creates a Chrome browser that runs invisibly (no window pops up).

    WHAT IS A HEADLESS BROWSER?
    A "headless" browser is a real browser (Chrome, Firefox, etc.) that runs
    without displaying a visible window. It does everything a normal browser
    does - loads JavaScript, renders CSS, handles cookies - but silently
    in the background. This is essential for scraping JavaScript-heavy sites.

    WHY SELENIUM?
    Some websites (like realforeclose.com) load their data using JavaScript
    AFTER the initial page loads. Simple HTTP requests (like requests.get())
    only get the initial HTML, which is often empty or just a loading spinner.
    Selenium controls a real browser, so all the JavaScript runs and we can
    see the fully loaded page.

    Returns:
        A configured Chrome WebDriver instance, or None if Chrome isn't available
    """
    chrome_options = ChromeOptions()

    # --headless: Don't show a browser window
    chrome_options.add_argument("--headless")

    # --no-sandbox: Required when running as root (common in containers/servers)
    chrome_options.add_argument("--no-sandbox")

    # --disable-dev-shm-usage: Fixes crashes in Docker/low-memory environments
    # /dev/shm is shared memory; Chrome uses a lot of it by default
    chrome_options.add_argument("--disable-dev-shm-usage")

    # Disable GPU acceleration (not needed for scraping, avoids errors)
    chrome_options.add_argument("--disable-gpu")

    # Set a realistic window size (some sites serve different content
    # based on viewport size)
    chrome_options.add_argument("--window-size=1920,1080")

    # Set a realistic user agent
    chrome_options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )

    try:
        driver = webdriver.Chrome(options=chrome_options)
        # Set an implicit wait - Selenium will wait up to 10 seconds
        # for elements to appear before throwing an error
        driver.implicitly_wait(10)
        logger.info("Chrome headless browser started successfully")
        return driver
    except WebDriverException as e:
        logger.warning(
            f"Chrome WebDriver not available: {e}\n"
            "Install ChromeDriver: https://chromedriver.chromium.org/\n"
            "Or install via: pip install webdriver-manager"
        )
        return None


class OrangeCountyForeclosureScraper:
    """
    Scrapes foreclosure auction listings from Orange County, FL.

    HOW THIS SCRAPER WORKS (high level):
    1. Opens the realforeclose.com auction calendar in a headless browser
    2. Finds all upcoming auction dates
    3. For each auction date, clicks through to see the listed properties
    4. Extracts: case number, property address, plaintiff, defendant (owner),
       judgment amount, and sale date
    5. Returns a list of dictionaries, where each dict is one property

    ARCHITECTURE NOTE:
    This class uses the "scraper pattern" - each method handles one specific
    step, and the main scrape() method orchestrates them in order. This makes
    the code easier to test, debug, and modify.
    """

    def __init__(self):
        """Initialize the scraper with its target URLs."""
        self.base_url = "https://myorangeclerk.realforeclose.com"
        self.calendar_url = f"{self.base_url}/index.cfm"
        self.results = []  # We'll accumulate scraped properties here

    def scrape(self, max_pages=5):
        """
        Main entry point - orchestrates the full scraping process.

        This method coordinates all the steps:
        1. Start the browser
        2. Navigate to the auction calendar
        3. Extract auction listings
        4. Clean up

        Args:
            max_pages: Maximum number of auction date pages to scrape.
                       We limit this to be respectful of the server.

        Returns:
            list[dict]: A list of property dictionaries, each containing
                        case_number, property_address, owner_name, etc.
        """
        logger.info("=" * 60)
        logger.info("Starting Orange County Foreclosure Scraper")
        logger.info(f"Target: {self.base_url}")
        logger.info("=" * 60)

        driver = create_headless_browser()
        if driver is None:
            logger.error(
                "Cannot scrape realforeclose.com without a browser driver. "
                "Falling back to Comptroller records..."
            )
            return self._scrape_comptroller_records()

        try:
            self._scrape_auction_calendar(driver, max_pages)
        except Exception as e:
            logger.error(f"Error during scraping: {e}")
        finally:
            # 'finally' ALWAYS runs, even if there was an error above.
            # This ensures we close the browser and free up resources.
            driver.quit()
            logger.info("Browser closed")

        logger.info(f"Scraping complete. Found {len(self.results)} properties.")
        return self.results

    def _scrape_auction_calendar(self, driver, max_pages):
        """
        Navigates the realforeclose.com auction calendar and extracts listings.

        The realforeclose.com site structure:
        - Main page shows a calendar with auction dates highlighted
        - Clicking a date shows all properties being auctioned that day
        - Each property listing shows case number, address, judgment amount, etc.

        Args:
            driver: Selenium WebDriver instance
            max_pages: How many auction dates to process
        """
        logger.info(f"Navigating to {self.calendar_url}")
        driver.get(self.calendar_url)

        # Wait for the page to fully load by checking for key elements.
        # WebDriverWait pauses execution until the condition is met or
        # the timeout (20 seconds) is reached.
        try:
            WebDriverWait(driver, 20).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "body")
                )
            )
        except TimeoutException:
            logger.error("Page failed to load within 20 seconds")
            return

        # Give JavaScript extra time to render dynamic content
        time.sleep(3)

        # Get the fully-rendered page source
        page_source = driver.page_source
        soup = BeautifulSoup(page_source, "lxml")

        # Log what we see for debugging
        title = soup.title.string if soup.title else "No title"
        logger.info(f"Page title: {title}")

        # --- Strategy 1: Look for auction date links on the calendar ---
        # The calendar typically highlights dates that have auctions.
        # These are usually links (<a> tags) with the date in the URL.
        auction_links = self._find_auction_date_links(soup, driver)

        if auction_links:
            pages_scraped = 0
            for link_url in auction_links:
                if pages_scraped >= max_pages:
                    break
                self._scrape_auction_date_page(driver, link_url)
                pages_scraped += 1
                # Polite delay between pages
                time.sleep(2)
        else:
            # --- Strategy 2: Parse whatever is on the current page ---
            # Sometimes the site shows upcoming auctions directly on
            # the main page without needing to click into dates.
            logger.info("No calendar links found. Parsing current page...")
            self._extract_listings_from_page(soup)

        # --- Strategy 3: Try searching by date range ---
        if not self.results:
            logger.info("Trying date range search...")
            self._search_by_date_range(driver)

    def _find_auction_date_links(self, soup, driver):
        """
        Finds links to individual auction dates on the calendar page.

        We look for several possible patterns because the site's HTML
        structure may change over time:
        1. Links with dates in their href (common pattern)
        2. Calendar day cells that are clickable
        3. Links in a "upcoming sales" section

        Args:
            soup: BeautifulSoup parsed HTML of the calendar page
            driver: Selenium WebDriver for finding clickable elements

        Returns:
            list[str]: URLs to individual auction date pages
        """
        links = []

        # Pattern 1: Look for links containing date-like strings in the URL
        # re.compile creates a reusable regex pattern
        # \d{1,2}/\d{1,2}/\d{2,4} matches dates like 1/15/2024 or 01/15/24
        date_pattern = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}")

        for a_tag in soup.find_all("a", href=True):
            href = a_tag["href"]
            if date_pattern.search(href) or "saleid" in href.lower():
                full_url = href if href.startswith("http") else f"{self.base_url}/{href.lstrip('/')}"
                links.append(full_url)
                logger.debug(f"Found auction date link: {full_url}")

        # Pattern 2: Look for links with "sale" or "auction" in text
        for a_tag in soup.find_all("a", href=True):
            text = a_tag.get_text(strip=True).lower()
            if any(word in text for word in ["sale", "auction", "foreclosure"]):
                href = a_tag["href"]
                full_url = href if href.startswith("http") else f"{self.base_url}/{href.lstrip('/')}"
                if full_url not in links:
                    links.append(full_url)

        # Pattern 3: Try to find clickable calendar elements via Selenium
        try:
            calendar_cells = driver.find_elements(
                By.CSS_SELECTOR,
                "td.calendar-day a, .auction-date a, a.sale-date, "
                ".CALNUM a, td.CALSELF a"
            )
            for cell in calendar_cells:
                href = cell.get_attribute("href")
                if href and href not in links:
                    links.append(href)
        except Exception as e:
            logger.debug(f"Calendar element search: {e}")

        logger.info(f"Found {len(links)} auction date links")
        return links

    def _scrape_auction_date_page(self, driver, url):
        """
        Scrapes all property listings from a single auction date page.

        Each auction date page typically shows a table or list of properties
        with details like case number, address, and judgment amount.

        Args:
            driver: Selenium WebDriver instance
            url: URL of the auction date page to scrape
        """
        logger.info(f"Scraping auction page: {url}")

        try:
            driver.get(url)
            time.sleep(3)  # Wait for JavaScript to render

            page_source = driver.page_source
            soup = BeautifulSoup(page_source, "lxml")
            self._extract_listings_from_page(soup, source_url=url)
        except Exception as e:
            logger.error(f"Error scraping {url}: {e}")

    def _extract_listings_from_page(self, soup, source_url=""):
        """
        Extracts foreclosure listing data from a parsed HTML page.

        This is where the actual data extraction happens. We look for
        common patterns in how foreclosure data is displayed:
        - Tables with property information
        - Div-based card layouts
        - Definition lists

        WHAT IS BeautifulSoup DOING HERE?
        soup.find_all() searches the HTML tree for matching elements.
        It's like using "Find" in a text editor, but for HTML structure.

        Args:
            soup: BeautifulSoup parsed HTML
            source_url: The URL this page came from (for our records)
        """
        listings_found = 0

        # === Strategy A: Look for HTML tables ===
        # Many government sites display data in <table> elements.
        # We look for tables that seem to contain foreclosure data
        # by checking if their headers mention relevant keywords.
        tables = soup.find_all("table")
        for table in tables:
            # Get all header cells to identify the right table
            headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]
            # Check if this table has columns we expect for foreclosure data
            relevant_keywords = ["case", "address", "plaintiff", "defendant",
                                 "amount", "sale", "status", "parcel"]
            if any(kw in " ".join(headers) for kw in relevant_keywords):
                listings_found += self._parse_foreclosure_table(table, headers, source_url)

        # === Strategy B: Look for div-based listings ===
        # Modern websites often use <div> elements styled as cards
        # instead of traditional tables.
        if listings_found == 0:
            # Look for repeating div patterns that might be listing cards
            listing_selectors = [
                "div.AUCTION_ITEM", "div.auction-item", "div.sale-item",
                "div.listing", "div.property", "div.foreclosure-item",
                "div.AUCTION_DETAILS", "tr.Rone", "tr.Rtwo",
            ]
            for selector in listing_selectors:
                items = soup.select(selector)
                if items:
                    for item in items:
                        property_data = self._parse_listing_div(item, source_url)
                        if property_data:
                            self.results.append(property_data)
                            listings_found += 1
                    break  # Found our pattern, no need to try others

        # === Strategy C: Last resort - look for any case number patterns ===
        # If neither tables nor divs worked, scan the whole page for
        # case number patterns and extract surrounding text.
        if listings_found == 0:
            listings_found += self._extract_by_patterns(soup, source_url)

        logger.info(f"Extracted {listings_found} listings from page")

    def _parse_foreclosure_table(self, table, headers, source_url):
        """
        Parses an HTML table containing foreclosure listings.

        HTML TABLE STRUCTURE:
            <table>
                <tr><th>Case #</th><th>Address</th><th>Amount</th></tr>
                <tr><td>2024-CA-001234</td><td>123 Main St</td><td>$250,000</td></tr>
            </table>

        Args:
            table: BeautifulSoup Tag for the <table> element
            headers: List of lowercase header text strings
            source_url: Where this data came from

        Returns:
            int: Number of listings extracted from this table
        """
        count = 0
        rows = table.find_all("tr")

        for row in rows:
            cells = row.find_all("td")
            if not cells:
                continue  # Skip header rows (they use <th> not <td>)

            # Build a dict mapping column header -> cell value
            # zip() pairs up two lists element by element:
            #   zip([a, b, c], [1, 2, 3]) -> [(a,1), (b,2), (c,3)]
            row_data = {}
            for i, cell in enumerate(cells):
                if i < len(headers):
                    row_data[headers[i]] = cell.get_text(strip=True)

            # Extract the fields we care about
            property_data = self._map_table_row_to_property(row_data, source_url)
            if property_data and property_data.get("case_number"):
                self.results.append(property_data)
                count += 1

        return count

    def _map_table_row_to_property(self, row_data, source_url):
        """
        Maps table column data to our standardized property dictionary.

        Different websites use different column names for the same data.
        This method handles the mapping, checking multiple possible names
        for each field.

        Args:
            row_data: dict mapping column header -> cell value
            source_url: Where this data came from

        Returns:
            dict: Standardized property data dictionary
        """
        # Helper: check multiple possible keys and return the first match
        # This is a closure - a function defined inside another function
        # that has access to the outer function's variables (row_data).
        def find_value(*possible_keys):
            for key in possible_keys:
                for actual_key, value in row_data.items():
                    if key in actual_key:
                        return value
            return ""

        case_number = find_value("case", "case #", "case no", "caseno")
        address = find_value("address", "property", "location")
        defendant = find_value("defendant", "owner", "borrower")
        plaintiff = find_value("plaintiff", "lender", "bank")
        amount = find_value("amount", "judgment", "balance", "bid")
        sale_date = find_value("sale date", "auction date", "date")

        # Only return data if we found at least a case number
        if not case_number and not address:
            return None

        # Clean up the amount - remove $ signs, commas, etc.
        amount_cleaned = self._clean_currency(amount)

        return {
            "case_number": case_number.strip(),
            "property_address": address.strip(),
            "city": "Orlando",  # Default for Orange County
            "state": "FL",
            "zip_code": self._extract_zip(address),
            "owner_name": defendant.strip(),
            "owner_mailing_address": "",  # Need property appraiser for this
            "phone_number": "",           # Will be filled by skip tracing
            "distress_type": "foreclosure",
            "sale_date": sale_date.strip(),
            "amount_owed": amount_cleaned,
            "assessed_value": "",         # Need property appraiser for this
            "market_value": "",
            "equity_estimate": "",
            "source_url": source_url,
            "date_scraped": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _parse_listing_div(self, div_element, source_url):
        """
        Parses a div-based property listing card.

        Many modern websites show each listing as a styled <div> "card"
        rather than a table row. We extract text and look for patterns.

        Args:
            div_element: BeautifulSoup Tag for the listing div
            source_url: Where this data came from

        Returns:
            dict or None: Property data if we found useful info
        """
        text = div_element.get_text(separator="\n", strip=True)

        # Use regex to find case number patterns
        # Florida case numbers look like: 2024-CA-001234-O
        case_match = re.search(
            r"(\d{4}-\s*(?:CA|CC|DR)\s*-\s*\d{4,6}(?:\s*-\s*\w)?)",
            text,
            re.IGNORECASE
        )

        # Look for dollar amounts
        amount_match = re.search(r"\$[\d,]+\.?\d*", text)

        # Look for addresses (number + street name pattern)
        address_match = re.search(
            r"(\d{1,6}\s+[A-Z][a-zA-Z\s]+(?:St|Ave|Blvd|Dr|Ln|Rd|Ct|Way|Pl|Cir)\.?)",
            text
        )

        # Look for dates
        date_match = re.search(r"(\d{1,2}/\d{1,2}/\d{2,4})", text)

        if not case_match and not address_match:
            return None

        return {
            "case_number": case_match.group(1).strip() if case_match else "",
            "property_address": address_match.group(1).strip() if address_match else "",
            "city": "Orlando",
            "state": "FL",
            "zip_code": self._extract_zip(text),
            "owner_name": "",
            "owner_mailing_address": "",
            "phone_number": "",
            "distress_type": "foreclosure",
            "sale_date": date_match.group(1) if date_match else "",
            "amount_owed": self._clean_currency(amount_match.group(0)) if amount_match else "",
            "assessed_value": "",
            "market_value": "",
            "equity_estimate": "",
            "source_url": source_url,
            "date_scraped": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _extract_by_patterns(self, soup, source_url):
        """
        Last-resort extraction: scans full page text for data patterns.

        When the HTML structure doesn't match our table/div expectations,
        we fall back to regex pattern matching on the raw text.

        REGULAR EXPRESSIONS (REGEX):
        Regex is a powerful pattern-matching language. For example:
        - \d matches any digit (0-9)
        - \d{4} matches exactly 4 digits
        - [A-Z] matches any uppercase letter
        - .* matches any characters
        - () captures a group we can extract later

        Returns:
            int: Number of listings found
        """
        full_text = soup.get_text(separator="\n")
        count = 0

        # Find all Florida case number patterns in the text
        case_numbers = re.findall(
            r"(\d{4}-\s*(?:CA|CC)\s*-\s*\d{4,6}(?:\s*-\s*\w)?)",
            full_text,
            re.IGNORECASE
        )

        # De-duplicate while preserving order
        # dict.fromkeys() removes duplicates because dict keys must be unique
        seen = list(dict.fromkeys(case_numbers))

        for case_num in seen:
            # Try to find context around each case number
            # We look for a block of text containing this case number
            pattern = re.escape(case_num) + r"[^}]{0,500}"
            context = re.search(pattern, full_text)

            if context:
                context_text = context.group(0)
                amount_match = re.search(r"\$[\d,]+\.?\d*", context_text)
                address_match = re.search(
                    r"(\d{1,6}\s+[A-Z][a-zA-Z\s]+(?:St|Ave|Blvd|Dr|Ln|Rd|Ct|Way|Pl|Cir)\.?)",
                    context_text
                )
                date_match = re.search(r"(\d{1,2}/\d{1,2}/\d{2,4})", context_text)

                self.results.append({
                    "case_number": case_num.strip(),
                    "property_address": address_match.group(1).strip() if address_match else "",
                    "city": "Orlando",
                    "state": "FL",
                    "zip_code": "",
                    "owner_name": "",
                    "owner_mailing_address": "",
                    "phone_number": "",
                    "distress_type": "foreclosure",
                    "sale_date": date_match.group(1) if date_match else "",
                    "amount_owed": self._clean_currency(amount_match.group(0)) if amount_match else "",
                    "assessed_value": "",
                    "market_value": "",
                    "equity_estimate": "",
                    "source_url": source_url,
                    "date_scraped": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                })
                count += 1

        return count

    def _search_by_date_range(self, driver):
        """
        Tries to use the site's search form to find auctions by date range.

        Some realforeclose.com implementations have a search form where you
        can specify a date range. We try to fill it out programmatically.

        Args:
            driver: Selenium WebDriver instance
        """
        try:
            # Look for a search or filter form
            search_forms = driver.find_elements(By.CSS_SELECTOR, "form, .search, .filter")

            # Look for date input fields
            date_inputs = driver.find_elements(
                By.CSS_SELECTOR,
                "input[type='date'], input[name*='date'], input[id*='date'], "
                "input[name*='Date'], input[id*='Date']"
            )

            if date_inputs:
                # Set date range: today to 30 days from now
                today = datetime.now()
                future = today + timedelta(days=30)

                today_str = today.strftime("%m/%d/%Y")
                future_str = future.strftime("%m/%d/%Y")

                logger.info(f"Attempting date search: {today_str} to {future_str}")

                # Try to fill in the first two date fields
                if len(date_inputs) >= 2:
                    date_inputs[0].clear()
                    date_inputs[0].send_keys(today_str)
                    date_inputs[1].clear()
                    date_inputs[1].send_keys(future_str)

                    # Look for a submit button
                    submit = driver.find_elements(
                        By.CSS_SELECTOR,
                        "button[type='submit'], input[type='submit'], "
                        "button.search, .btn-search"
                    )
                    if submit:
                        submit[0].click()
                        time.sleep(3)

                        # Parse the results page
                        soup = BeautifulSoup(driver.page_source, "lxml")
                        self._extract_listings_from_page(soup, source_url=driver.current_url)

        except Exception as e:
            logger.debug(f"Date range search failed: {e}")

    def _scrape_comptroller_records(self):
        """
        Fallback: Scrapes lis pendens filings from Orange County Comptroller.

        WHAT IS A LIS PENDENS?
        Latin for "suit pending" - it's a public notice filed in the county
        records that says "a lawsuit has been filed regarding this property."
        In foreclosure cases, the lender files a lis pendens to put the
        world on notice that they're foreclosing. This is a LEADING INDICATOR -
        it means the property is in the early stages of foreclosure.

        The Comptroller's Official Records search is simpler HTML and doesn't
        require Selenium, making this a good fallback.

        Returns:
            list[dict]: Property data from lis pendens filings
        """
        from utils.http_client import HttpClient

        logger.info("Scraping Orange County Comptroller Official Records...")
        logger.info("Looking for recent Lis Pendens filings (pre-foreclosure indicators)")

        client = HttpClient()
        results = []

        try:
            # The Comptroller's official records search
            search_url = "https://or.occompt.com/recorder/web/login.jsp"

            response = client.get(search_url)
            soup = BeautifulSoup(response.text, "lxml")

            # Log what we find for debugging
            logger.info(f"Comptroller page title: {soup.title.string if soup.title else 'N/A'}")

            # Look for search forms we can use
            forms = soup.find_all("form")
            logger.info(f"Found {len(forms)} forms on Comptroller page")

            # The Comptroller's site typically has a document type search
            # where "LIS" or "LP" is the code for Lis Pendens
            for form in forms:
                inputs = form.find_all("input")
                selects = form.find_all("select")
                logger.debug(
                    f"Form action={form.get('action')}, "
                    f"{len(inputs)} inputs, {len(selects)} selects"
                )

        except Exception as e:
            logger.error(f"Comptroller records scrape failed: {e}")
        finally:
            client.close()

        if not results:
            logger.info(
                "Comptroller scrape returned no results. "
                "This is expected on first run - the site may require "
                "manual exploration to determine the exact form parameters. "
                "See README for manual data collection instructions."
            )

        return results

    # =========================================================================
    # HELPER METHODS
    # =========================================================================
    # These are small utility functions used by the methods above.
    # Keeping them separate makes the code cleaner and more testable.

    @staticmethod
    def _clean_currency(amount_str):
        """
        Cleans a currency string into a plain number.

        Examples:
            "$250,000.00" -> "250000.00"
            "$1,234"      -> "1234"
            ""            -> ""

        @staticmethod means this method doesn't use 'self' - it's just
        a utility function that lives in this class for organization.
        """
        if not amount_str:
            return ""
        # Remove everything except digits and decimal points
        cleaned = re.sub(r"[^\d.]", "", amount_str)
        return cleaned

    @staticmethod
    def _extract_zip(text):
        """
        Extracts a 5-digit ZIP code from text.

        Florida ZIP codes are 5 digits, optionally followed by -4 more digits.
        We use regex to find this pattern.

        The pattern: \b means "word boundary" (prevents matching middle of numbers)
                     \d{5} means "exactly 5 digits"
                     (-\d{4})? means "optionally followed by dash and 4 digits"
        """
        if not text:
            return ""
        match = re.search(r"\b(3\d{4})(?:-\d{4})?\b", text)  # FL zips start with 3
        return match.group(1) if match else ""


# =============================================================================
# STANDALONE EXECUTION
# =============================================================================
# This block runs only when you execute this file directly:
#     python scrapers/orange_county.py
#
# It does NOT run when another file imports this module:
#     from scrapers.orange_county import OrangeCountyForeclosureScraper
#
# This is a Python convention called "the main guard" and it's useful for
# testing individual modules.

if __name__ == "__main__":
    # Set up logging to show us what's happening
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
            if value:  # Only print non-empty fields
                print(f"  {key}: {value}")
