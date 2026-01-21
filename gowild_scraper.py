"""
GoWild! Pass Flight Scraper

Automates searching Frontier Airlines for GoWild! pass availability.
Uses Playwright for browser automation and loads saved session cookies.
"""

import json
import time
import random
from datetime import datetime, timedelta
from playwright.sync_api import sync_playwright, Page, Browser
import pandas as pd


# -----------------------------------------------------------------------------
# Frontier destination airports (common GoWild! destinations from major hubs)
# This list covers most Frontier destinations - adjust based on your origin
# -----------------------------------------------------------------------------
FRONTIER_DESTINATIONS = [
    "ATL", "AUS", "BNA", "BOI", "BOS", "BUF", "BWI", "CHS", "CLE", "CLT",
    "CVG", "DCA", "DEN", "DFW", "DSM", "DTW", "ELP", "EWR", "FLL", "GRR",
    "HOU", "IAH", "IND", "ISP", "JAX", "LAS", "LAX", "LGA", "MCI", "MCO",
    "MDW", "MEM", "MIA", "MKE", "MSP", "MSY", "OAK", "OMA", "ONT", "ORD",
    "PBI", "PDX", "PHL", "PHX", "PIT", "PVD", "RDU", "RSW", "SAN", "SAT",
    "SDF", "SEA", "SFO", "SJC", "SJU", "SLC", "SMF", "SNA", "STL", "TPA",
    "TUL", "TUS", "XNA"
]


class GoWildScraper:
    """
    Scraper for Frontier Airlines GoWild! pass flight availability.

    Loads session cookies to maintain login state and searches for
    GoWild! pricing across all destinations from a given origin.
    """

    def __init__(self, cookies_path: str = "cookies.json"):
        self.cookies_path = cookies_path
        self.browser: Browser = None
        self.page: Page = None
        self.results = []

    def _load_cookies(self) -> list:
        """Load saved session cookies from JSON file."""
        try:
            with open(self.cookies_path, "r") as f:
                cookies = json.load(f)
            return cookies
        except FileNotFoundError:
            raise FileNotFoundError(
                f"Cookies file not found: {self.cookies_path}\n"
                "Please export your Frontier session cookies to this file."
            )
        except json.JSONDecodeError:
            raise ValueError(f"Invalid JSON in cookies file: {self.cookies_path}")

    def _throttle(self):
        """Add random delay between requests to avoid rate limiting."""
        delay = random.uniform(2.0, 4.0)
        time.sleep(delay)

    def _format_date_for_url(self, date_str: str) -> str:
        """Convert date from YYYY-MM-DD to MM/DD/YYYY for Frontier URL."""
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%m/%d/%Y")

    def _build_search_url(self, origin: str, destination: str, date: str) -> str:
        """
        Build Frontier flight search URL.

        Uses one-way search to check individual leg pricing.
        """
        formatted_date = self._format_date_for_url(date)
        # Frontier's booking URL structure
        url = (
            f"https://booking.flyfrontier.com/Flight/Select?"
            f"o1={origin}&d1={destination}&dd1={formatted_date}"
            f"&ADT=1&CHD=0&INF=0&mon=true"
        )
        return url

    def _extract_gowild_price(self) -> dict | None:
        """
        Extract GoWild! pass price from the current search results page.

        Returns dict with flight info or None if no GoWild! availability.
        """
        try:
            # Wait for flight results to load
            self.page.wait_for_selector(
                ".flight-select, .no-flights-message, .error-message",
                timeout=15000
            )

            # Check if no flights available
            no_flights = self.page.query_selector(".no-flights-message")
            if no_flights:
                return None

            # Look for GoWild! fare class (typically marked with special styling)
            # Frontier uses various selectors - these are common patterns
            gowild_selectors = [
                "[data-fare-type='gowild']",
                ".gowild-fare",
                ".fare-gowild",
                ".discount-den-fare",  # GoWild! is part of Discount Den
                "[class*='gowild']",
                "[class*='GoWild']"
            ]

            gowild_element = None
            for selector in gowild_selectors:
                gowild_element = self.page.query_selector(selector)
                if gowild_element:
                    break

            # If no specific GoWild! element, look for the lowest fare
            # GoWild! fares typically show $0 base + taxes/fees
            if not gowild_element:
                # Try to find fare prices and look for GoWild! pattern
                fare_elements = self.page.query_selector_all(".fare-price, .price-amount, [class*='price']")

                for elem in fare_elements:
                    text = elem.inner_text()
                    # GoWild! shows taxes/fees only (usually $0 + small amount)
                    if "$" in text:
                        return self._parse_price_element(elem)

            if gowild_element:
                return self._parse_price_element(gowild_element)

            # Fallback: try to get any available price
            price_element = self.page.query_selector(".flight-price, .total-price")
            if price_element:
                return self._parse_price_element(price_element)

            return None

        except Exception as e:
            print(f"Error extracting price: {e}")
            return None

    def _parse_price_element(self, element) -> dict | None:
        """Parse price from a DOM element."""
        try:
            text = element.inner_text()
            # Extract numeric price from text like "$23.45" or "23.45"
            import re
            match = re.search(r'\$?([\d,]+\.?\d*)', text)
            if match:
                price_str = match.group(1).replace(",", "")
                price = float(price_str)
                return {"price": price, "raw_text": text.strip()}
            return None
        except Exception:
            return None

    def _search_flight(self, origin: str, destination: str, date: str) -> dict | None:
        """
        Search for a single flight and extract GoWild! pricing.

        Returns dict with destination, date, and price, or None if unavailable.
        """
        if origin == destination:
            return None

        url = self._build_search_url(origin, destination, date)

        try:
            self.page.goto(url, wait_until="networkidle", timeout=30000)
            self._throttle()

            price_info = self._extract_gowild_price()

            if price_info:
                return {
                    "destination": destination,
                    "date": date,
                    "price": price_info["price"],
                    "raw_text": price_info.get("raw_text", "")
                }
            return None

        except Exception as e:
            print(f"Error searching {origin} -> {destination} on {date}: {e}")
            return None

    def search_all_destinations(
        self,
        origin: str,
        outbound_date: str,
        return_date: str,
        progress_callback=None
    ) -> pd.DataFrame:
        """
        Search all Frontier destinations for GoWild! one-way availability.

        Args:
            origin: Origin airport code (e.g., "MCI")
            outbound_date: Departure date (YYYY-MM-DD)
            return_date: Return date (YYYY-MM-DD)
            progress_callback: Optional callback for progress updates

        Returns:
            DataFrame with search results sorted by total cost
        """
        results = []
        destinations = [d for d in FRONTIER_DESTINATIONS if d != origin]
        total = len(destinations)

        with sync_playwright() as p:
            # Launch browser in headed mode for debugging, headless for production
            self.browser = p.chromium.launch(headless=True)
            context = self.browser.new_context()

            # Load session cookies
            cookies = self._load_cookies()
            context.add_cookies(cookies)

            self.page = context.new_page()

            for idx, dest in enumerate(destinations):
                if progress_callback:
                    progress_callback(idx + 1, total, dest)

                # Search outbound one-way flight
                outbound = self._search_flight(origin, dest, outbound_date)
                if not outbound:
                    continue  # No outbound availability

                # Search return one-way flight
                return_flight = self._search_flight(dest, origin, return_date)
                if not return_flight:
                    continue  # No return availability

                # Calculate total and store result
                total_cost = outbound["price"] + return_flight["price"]
                results.append({
                    "destination": dest,
                    "outbound_date": outbound_date,
                    "outbound_price": outbound["price"],
                    "return_date": return_date,
                    "return_price": return_flight["price"],
                    "total_cost": total_cost
                })

            self.browser.close()

        # Convert to DataFrame and sort by total cost
        if results:
            df = pd.DataFrame(results)
            df = df.sort_values("total_cost").reset_index(drop=True)
            return df
        else:
            return pd.DataFrame(columns=[
                "destination", "outbound_date", "outbound_price",
                "return_date", "return_price", "total_cost"
            ])


# -----------------------------------------------------------------------------
# Standalone testing
# -----------------------------------------------------------------------------
if __name__ == "__main__":
    # Test the scraper directly
    scraper = GoWildScraper()

    def print_progress(current, total, dest):
        print(f"Searching {current}/{total}: {dest}")

    results = scraper.search_all_destinations(
        origin="MCI",
        outbound_date="2025-02-01",
        return_date="2025-02-05",
        progress_callback=print_progress
    )

    print("\nResults:")
    print(results.to_string())
