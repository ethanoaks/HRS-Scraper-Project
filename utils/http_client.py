"""
utils/http_client.py - A reusable HTTP client with polite scraping behavior.

PYTHON CONCEPTS COVERED:
- Classes and Objects: We create a reusable "HttpClient" that bundles together
  all the logic for making web requests politely.
- Context Managers: The 'with' statement for automatic cleanup.
- Exception Handling: try/except blocks to handle network errors gracefully.
- Decorators: @retry automatically retries failed requests.
- Type Hints: The ': str' and '-> Response' annotations that document what
  types of data functions expect and return.

WHY THIS MODULE?
Instead of calling requests.get() directly everywhere, we wrap it in a class
that automatically:
  1. Rotates User-Agent headers (so we look like different browsers)
  2. Adds random delays between requests (so we don't overwhelm servers)
  3. Retries failed requests with exponential backoff
  4. Logs what's happening for debugging
"""

import time      # For adding delays between requests
import random    # For randomizing delays (looks more human)
import logging   # For recording what our scraper is doing

import requests  # The library that actually makes HTTP requests
from requests import Response  # Type hint for what requests.get() returns
from tenacity import (  # Retry logic library
    retry,              # The decorator that adds retry behavior
    stop_after_attempt, # Stop retrying after N attempts
    wait_exponential,   # Wait longer between each retry (2s, 4s, 8s...)
    retry_if_exception_type,  # Only retry on certain errors
)

# Try to import fake_useragent; fall back gracefully if not installed
try:
    from fake_useragent import UserAgent
    _ua = UserAgent()
except ImportError:
    _ua = None

# Import our project settings
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import (
    DEFAULT_HEADERS,
    REQUEST_DELAY_MIN,
    REQUEST_DELAY_MAX,
    REQUEST_TIMEOUT,
    MAX_RETRIES,
)

# Set up logging - this prints timestamped messages so we can debug issues
# logging.getLogger(__name__) creates a logger named after this file
logger = logging.getLogger(__name__)


class HttpClient:
    """
    A polite HTTP client that adds delays, rotates user agents, and retries.

    WHAT IS A CLASS?
    A class is a blueprint for creating objects. Think of it like a cookie
    cutter - the class defines the shape, and each object is a cookie.

    This class bundles together:
    - A requests.Session (keeps cookies and connection alive between requests)
    - Methods for making GET and POST requests politely
    - Automatic retry logic for when requests fail
    """

    def __init__(self):
        """
        __init__ is the "constructor" - it runs when you create a new HttpClient.

        Example:
            client = HttpClient()  # This calls __init__ automatically
        """
        # A Session object persists cookies across requests (like a real browser)
        # This is important because many websites require cookies to function
        self.session = requests.Session()

        # Set default headers on the session so every request includes them
        self.session.headers.update(DEFAULT_HEADERS)

        # Track when we last made a request (for rate limiting)
        self._last_request_time = 0

    def _get_random_user_agent(self) -> str:
        """
        Returns a random, realistic browser User-Agent string.

        WHY? Websites track User-Agent strings. If they see the same one
        making hundreds of requests, they'll block you. By rotating through
        different ones, each request looks like it's from a different person.

        The -> str "return type hint" tells other developers (and your IDE)
        that this method returns a string.
        """
        if _ua is not None:
            try:
                return _ua.random
            except Exception:
                pass
        # Fallback if fake_useragent isn't available or fails
        return DEFAULT_HEADERS["User-Agent"]

    def _polite_delay(self):
        """
        Waits a random amount of time between requests.

        WHY? Hammering a server with rapid-fire requests is:
        1. Rude (it can slow down the site for real users)
        2. Risky (the server will block your IP address)
        3. Unnecessary (we're not in a hurry)

        random.uniform(a, b) returns a random float between a and b.
        time.sleep(n) pauses execution for n seconds.
        """
        # Calculate how long since our last request
        elapsed = time.time() - self._last_request_time

        # Only wait if we haven't waited long enough already
        if elapsed < REQUEST_DELAY_MIN:
            delay = random.uniform(REQUEST_DELAY_MIN, REQUEST_DELAY_MAX)
            logger.debug(f"Polite delay: waiting {delay:.1f} seconds...")
            time.sleep(delay)

    @retry(
        stop=stop_after_attempt(MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type((
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.HTTPError,
        )),
        reraise=True,
    )
    def get(self, url: str, **kwargs) -> Response:
        """
        Makes a GET request with polite delays and automatic retries.

        WHAT IS A GET REQUEST?
        When you type a URL in your browser and hit Enter, your browser sends
        a GET request to that server asking for the page content. That's
        exactly what this method does, but programmatically.

        WHAT IS **kwargs?
        **kwargs lets this method accept any extra keyword arguments and pass
        them along to requests.get(). For example:
            client.get(url, params={"page": 2})
        The params={"page": 2} gets captured in kwargs and forwarded.

        THE @retry DECORATOR:
        The @retry above this method is a "decorator" - it wraps the method
        in retry logic. If the request fails with a ConnectionError, Timeout,
        or HTTPError, it will automatically retry up to MAX_RETRIES times,
        waiting longer between each attempt (exponential backoff).

        Args:
            url: The web address to request
            **kwargs: Extra arguments passed to requests.get()

        Returns:
            A Response object containing the server's reply
        """
        # Be polite - wait before making the request
        self._polite_delay()

        # Rotate User-Agent for this request
        self.session.headers["User-Agent"] = self._get_random_user_agent()

        logger.info(f"GET {url}")

        # Make the actual request
        # timeout=REQUEST_TIMEOUT means "give up if no response in N seconds"
        response = self.session.get(url, timeout=REQUEST_TIMEOUT, **kwargs)

        # Record when this request happened (for rate limiting)
        self._last_request_time = time.time()

        # raise_for_status() throws an error if the response code indicates
        # failure (4xx or 5xx status codes). This triggers the @retry logic.
        response.raise_for_status()

        return response

    @retry(
        stop=stop_after_attempt(MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type((
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.HTTPError,
        )),
        reraise=True,
    )
    def post(self, url: str, **kwargs) -> Response:
        """
        Makes a POST request with polite delays and automatic retries.

        WHAT IS A POST REQUEST?
        While GET requests ask for data, POST requests send data TO a server.
        For example, when you fill out a search form on a website and click
        "Search", your browser sends a POST request with your search terms.

        We need POST for websites that require form submissions to show results.
        """
        self._polite_delay()
        self.session.headers["User-Agent"] = self._get_random_user_agent()

        logger.info(f"POST {url}")

        response = self.session.post(url, timeout=REQUEST_TIMEOUT, **kwargs)
        self._last_request_time = time.time()
        response.raise_for_status()

        return response

    def close(self):
        """Clean up the session when we're done."""
        self.session.close()
