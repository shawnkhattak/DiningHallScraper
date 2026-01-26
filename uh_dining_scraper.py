#!/usr/bin/env python3
"""
University of Houston Dining Hall Menu Scraper

Scrapes today's menu from Cougar Woods and Moody Towers dining commons
using the DineOnCampus API.

Usage:
    python uh_dining_scraper.py                  # Scrape today's menu
    python uh_dining_scraper.py --date 2026-01-27  # Scrape specific date
    python uh_dining_scraper.py --help            # Show help
"""

import argparse
import json
import time
import re
import sys
from datetime import datetime
from pathlib import Path

try:
    import cloudscraper
except ImportError:
    print("Error: cloudscraper not installed. Run: pip install cloudscraper")
    sys.exit(1)

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import TimeoutException
    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False
    print("Warning: Selenium not available. Will try API-only approach.")


# DineOnCampus API endpoints
API_BASE = "https://api.dineoncampus.com/v1"

# UH dining hall pages
DINING_LOCATIONS = {
    "Cougar Woods 24/7 Dining Commons": {
        "url": "https://dineoncampus.com/uh/locations/24-7-cougar-woods-dining-commons",
        "location_id": None  # Will be discovered
    },
    "Moody Towers Dining Commons": {
        "url": "https://dineoncampus.com/uh/locations/moody-towers-dining-commons",
        "location_id": None  # Will be discovered
    }
}

# UH Site ID (discovered via network inspection)
UH_SITE_ID = "5925f42eee596f0f95969b10"

# Known UH location IDs (fallback - discovered through network inspection)
# These may change, so the scraper will try to discover them first
KNOWN_LOCATION_IDS = {
    "Cougar Woods 24/7 Dining Commons": None,
    "Moody Towers Dining Commons": None
}


class DiningHallScraper:
    def __init__(self):
        self.scraper = cloudscraper.create_scraper(
            browser={
                'browser': 'chrome',
                'platform': 'darwin',
                'desktop': True
            }
        )
        self.scraper.headers.update({
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'en-US,en;q=0.9',
            'Origin': 'https://dineoncampus.com',
            'Referer': 'https://dineoncampus.com/',
        })
        self.driver = None
        self.site_id = None
        self.location_ids = {}

    def setup_selenium(self):
        """Initialize Selenium WebDriver for ID discovery."""
        if not SELENIUM_AVAILABLE:
            return False

        try:
            options = Options()
            options.add_argument('--headless')
            options.add_argument('--no-sandbox')
            options.add_argument('--disable-dev-shm-usage')
            options.add_argument('--disable-gpu')
            options.add_argument('--window-size=1920,1080')
            options.add_argument('--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

            # Enable network logging
            options.set_capability('goog:loggingPrefs', {'performance': 'ALL'})

            self.driver = webdriver.Chrome(options=options)
            return True
        except Exception as e:
            print(f"Warning: Could not initialize Selenium: {e}")
            return False

    def discover_ids_from_page(self, location_name, url):
        """Use Selenium to discover location_id from network requests."""
        if not self.driver:
            return None

        print(f"  Discovering ID for {location_name}...")

        try:
            self.driver.get(url)
            # Wait longer for JS to load and make API calls
            time.sleep(5)

            # Scroll down to trigger any lazy loading
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)

            # Try to find location ID in network logs
            logs = self.driver.get_log('performance')
            found_ids = set()

            for log in logs:
                try:
                    message = json.loads(log['message'])
                    method = message['message'].get('method', '')

                    # Check both request and response URLs
                    url_from_log = ''
                    if 'params' in message['message']:
                        params = message['message']['params']
                        if 'request' in params:
                            url_from_log = params['request'].get('url', '')
                        elif 'response' in params:
                            url_from_log = params['response'].get('url', '')
                        elif 'documentURL' in params:
                            url_from_log = params['documentURL']

                    if not url_from_log:
                        continue

                    # Look for API calls with location ID
                    if 'api.dineoncampus.com' in url_from_log:
                        # Extract location ID from URL path
                        match = re.search(r'/location/([a-f0-9]{24})', url_from_log)
                        if match:
                            found_ids.add(match.group(1))

                        # Also check for location_id query param
                        match = re.search(r'location_id=([a-f0-9]{24})', url_from_log)
                        if match:
                            found_ids.add(match.group(1))

                    # Also check for site_id
                    if 'site_id=' in url_from_log and not self.site_id:
                        match = re.search(r'site_id=([a-f0-9]{24})', url_from_log)
                        if match:
                            self.site_id = match.group(1)
                            print(f"    Found site ID: {self.site_id}")

                except (KeyError, TypeError, json.JSONDecodeError):
                    continue

            if found_ids:
                location_id = list(found_ids)[0]  # Take the first one found
                print(f"    Found location ID from network: {location_id}")
                return location_id

            # Alternative: try to find in page source
            page_source = self.driver.page_source

            # Look for location ID in script tags, data attributes, or JSON
            id_patterns = [
                r'"location_id"\s*:\s*"([a-f0-9]{24})"',
                r'"id"\s*:\s*"([a-f0-9]{24})"',
                r'location[/_-]?id["\']?\s*[:=]\s*["\']([a-f0-9]{24})["\']',
                r'/location/([a-f0-9]{24})',
                r'data-location["\']?\s*[:=]\s*["\']([a-f0-9]{24})["\']',
            ]

            for pattern in id_patterns:
                matches = re.findall(pattern, page_source, re.IGNORECASE)
                if matches:
                    location_id = matches[0]
                    print(f"    Found location ID in page source: {location_id}")
                    return location_id

        except Exception as e:
            print(f"    Error discovering ID: {e}")

        return None

    def discover_all_locations(self):
        """Try to discover site_id and all location IDs for UH."""
        print("\nDiscovering UH dining hall IDs...")

        # Use known site ID
        self.site_id = UH_SITE_ID
        print(f"  Using known UH site ID: {self.site_id}")

        # Try to get locations list from API
        try:
            resp = self.scraper.get(
                f"{API_BASE}/locations/all_locations?site_id={self.site_id}&platform=0",
                timeout=15
            )
            if resp.status_code == 200:
                data = resp.json()
                locations = data.get('locations', [])
                print(f"  Found {len(locations)} total locations")
                for loc in locations:
                    name = loc.get('name', '')
                    loc_id = loc.get('id')
                    name_lower = name.lower()
                    if 'cougar woods' in name_lower or '24-7' in name_lower or '24/7' in name_lower:
                        self.location_ids["Cougar Woods 24/7 Dining Commons"] = loc_id
                        print(f"  Found Cougar Woods ID: {loc_id} ({name})")
                    elif 'moody' in name_lower:
                        self.location_ids["Moody Towers Dining Commons"] = loc_id
                        print(f"  Found Moody Towers ID: {loc_id} ({name})")
        except Exception as e:
            print(f"  Could not get locations from API: {e}")

        # If API didn't work, try Selenium to intercept network requests
        if not self.location_ids:
            print("  API discovery failed, trying Selenium...")
            if self.setup_selenium():
                for name, info in DINING_LOCATIONS.items():
                    loc_id = self.discover_ids_from_page(name, info['url'])
                    if loc_id:
                        self.location_ids[name] = loc_id

                if self.driver:
                    self.driver.quit()
                    self.driver = None

        # Use known IDs as fallback
        for name, known_id in KNOWN_LOCATION_IDS.items():
            if name not in self.location_ids and known_id:
                self.location_ids[name] = known_id
                print(f"  Using known ID for {name}: {known_id}")

        return len(self.location_ids) > 0

    def get_periods(self, location_id, date_str):
        """Get available meal periods for a location on a given date."""
        url = f"{API_BASE}/location/{location_id}/periods"
        params = {
            'platform': '0',
            'date': date_str
        }

        try:
            time.sleep(1)  # Rate limiting
            resp = self.scraper.get(url, params=params, timeout=15)

            if resp.status_code == 200:
                return resp.json()
            else:
                print(f"    Periods request failed: {resp.status_code}")
                return None
        except Exception as e:
            print(f"    Error getting periods: {e}")
            return None

    def get_menu_for_period(self, location_id, period_id, date_str):
        """Get menu items for a specific period."""
        url = f"{API_BASE}/location/{location_id}/periods/{period_id}"
        params = {
            'platform': '0',
            'date': date_str
        }

        try:
            time.sleep(1)  # Rate limiting
            resp = self.scraper.get(url, params=params, timeout=15)

            if resp.status_code == 200:
                return resp.json()
            else:
                print(f"    Menu request failed: {resp.status_code}")
                return None
        except Exception as e:
            print(f"    Error getting menu: {e}")
            return None

    def parse_menu_data(self, menu_data):
        """Parse menu data into structured format."""
        if not menu_data:
            return []

        stations = []

        # Navigate to categories/stations
        menu = menu_data.get('menu', {})
        periods = menu.get('periods', {})
        categories = periods.get('categories', [])

        for category in categories:
            station_name = category.get('name', 'Unknown Station')
            items = []

            for item in category.get('items', []):
                item_data = {
                    'name': item.get('name', ''),
                    'description': item.get('desc', ''),
                    'portion': item.get('portion', ''),
                    'dietary_info': {
                        'calories': None,
                        'labels': [],
                        'allergens': [],
                        'is_vegetarian': False,
                        'is_vegan': False,
                        'is_gluten_free': False
                    }
                }

                # Extract nutrients
                nutrients = item.get('nutrients', [])
                for nutrient in nutrients:
                    if nutrient.get('name', '').lower() == 'calories':
                        item_data['dietary_info']['calories'] = nutrient.get('value')

                # Extract dietary labels
                filters = item.get('filters', [])
                for f in filters:
                    label = f.get('name', '')
                    item_data['dietary_info']['labels'].append(label)

                    label_lower = label.lower()
                    if 'vegetarian' in label_lower:
                        item_data['dietary_info']['is_vegetarian'] = True
                    if 'vegan' in label_lower:
                        item_data['dietary_info']['is_vegan'] = True
                    if 'gluten' in label_lower and 'free' in label_lower:
                        item_data['dietary_info']['is_gluten_free'] = True

                # Extract allergens
                allergens = item.get('allergens', [])
                for allergen in allergens:
                    item_data['dietary_info']['allergens'].append(allergen.get('name', ''))

                # Clean up empty fields
                if not item_data['dietary_info']['labels']:
                    del item_data['dietary_info']['labels']
                if not item_data['dietary_info']['allergens']:
                    del item_data['dietary_info']['allergens']
                if not item_data['description']:
                    del item_data['description']
                if not item_data['portion']:
                    del item_data['portion']

                items.append(item_data)

            if items:
                stations.append({
                    'station': station_name,
                    'items': items
                })

        return stations

    def scrape_location(self, location_name, location_id, date_str):
        """Scrape menu for a single location."""
        print(f"\nScraping {location_name}...")

        location_data = {
            'name': location_name,
            'date': date_str,
            'meals': [],
            'error': None
        }

        # Get available periods
        periods_data = self.get_periods(location_id, date_str)

        if not periods_data:
            location_data['error'] = "Could not retrieve meal periods"
            return location_data

        periods = periods_data.get('periods', [])

        if not periods:
            location_data['status'] = "closed"
            location_data['message'] = "No meal periods available for today (location may be closed)"
            print(f"  Location appears to be closed today")
            return location_data

        print(f"  Found {len(periods)} meal period(s)")

        for period in periods:
            period_name = period.get('name', 'Unknown')
            period_id = period.get('id')

            print(f"  Fetching {period_name} menu...")

            meal_data = {
                'meal_period': period_name,
                'stations': []
            }

            menu_response = self.get_menu_for_period(location_id, period_id, date_str)

            if menu_response:
                meal_data['stations'] = self.parse_menu_data(menu_response)
                print(f"    Found {len(meal_data['stations'])} station(s)")
            else:
                meal_data['error'] = "Could not retrieve menu data"

            location_data['meals'].append(meal_data)

        return location_data

    def scrape_all(self, date_str=None):
        """Scrape menus from all configured locations."""
        if date_str is None:
            date_str = datetime.now().strftime('%Y-%m-%d')

        print(f"UH Dining Hall Menu Scraper")
        print(f"Date: {date_str}")
        print("=" * 50)

        # Discover location IDs if not already known
        if not self.discover_all_locations():
            print("\nError: Could not discover any location IDs.")
            print("The website may have changed or is blocking requests.")
            print("\nTrying alternative approach with Selenium...")

            # Try Selenium-based scraping as fallback
            return self.scrape_with_selenium(date_str)

        results = {
            'scrape_date': date_str,
            'scrape_timestamp': datetime.now().isoformat(),
            'locations': []
        }

        for location_name, location_id in self.location_ids.items():
            location_data = self.scrape_location(location_name, location_id, date_str)
            results['locations'].append(location_data)

        return results

    def scrape_with_selenium(self, date_str):
        """Fallback: scrape menu directly from rendered page using Selenium."""
        if not SELENIUM_AVAILABLE:
            return {
                'scrape_date': date_str,
                'scrape_timestamp': datetime.now().isoformat(),
                'error': 'Selenium not available and API discovery failed',
                'locations': []
            }

        results = {
            'scrape_date': date_str,
            'scrape_timestamp': datetime.now().isoformat(),
            'locations': []
        }

        if not self.setup_selenium():
            results['error'] = 'Could not initialize Selenium'
            return results

        try:
            for location_name, info in DINING_LOCATIONS.items():
                print(f"\nScraping {location_name} with Selenium...")

                location_data = {
                    'name': location_name,
                    'date': date_str,
                    'meals': [],
                    'error': None
                }

                try:
                    self.driver.get(info['url'])
                    time.sleep(5)  # Wait for JS to render

                    # Try to find menu data in page
                    page_source = self.driver.page_source

                    # Look for embedded JSON data
                    json_pattern = r'__NEXT_DATA__["\s]*>([^<]+)<'
                    match = re.search(json_pattern, page_source)

                    if match:
                        try:
                            next_data = json.loads(match.group(1))
                            # Parse Next.js data structure for menu info
                            # This would need customization based on actual page structure
                            location_data['raw_data'] = "Found Next.js data (parsing required)"
                        except json.JSONDecodeError:
                            pass

                    # Alternative: parse visible HTML elements
                    # This is a simplified example - would need adjustment based on actual HTML
                    try:
                        meal_sections = self.driver.find_elements(By.CSS_SELECTOR, '[class*="meal"], [class*="period"]')
                        for section in meal_sections:
                            # Extract meal period and items
                            pass
                    except Exception:
                        pass

                    if not location_data['meals']:
                        location_data['error'] = 'Could not parse menu from page'

                except Exception as e:
                    location_data['error'] = f'Selenium error: {str(e)}'

                results['locations'].append(location_data)

        finally:
            if self.driver:
                self.driver.quit()

        return results

    def save_results(self, results, output_dir='.'):
        """Save results to a JSON file."""
        date_str = results.get('scrape_date', datetime.now().strftime('%Y-%m-%d'))
        filename = f"uh_dining_menu_{date_str}.json"
        filepath = Path(output_dir) / filename

        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=2, ensure_ascii=False)

        print(f"\nResults saved to: {filepath}")
        return filepath


def print_menu_summary(results):
    """Print a human-readable summary of the menu."""
    print("\n" + "=" * 60)
    print("MENU SUMMARY")
    print("=" * 60)

    for location in results.get('locations', []):
        print(f"\n{'=' * 60}")
        print(f"📍 {location['name']}")
        print(f"   Date: {location['date']}")
        print("=" * 60)

        if location.get('status') == 'closed':
            print(f"   ℹ️  {location.get('message', 'Location is closed today')}")
            continue

        if location.get('error'):
            print(f"   ⚠️  Error: {location['error']}")
            continue

        for meal in location.get('meals', []):
            print(f"\n   🍽️  {meal['meal_period']}")
            print("   " + "-" * 40)

            if meal.get('error'):
                print(f"      ⚠️  {meal['error']}")
                continue

            for station in meal.get('stations', []):
                print(f"\n      📌 {station['station']}")

                for item in station.get('items', []):
                    name = item['name']
                    dietary = item.get('dietary_info', {})

                    # Build dietary flags
                    flags = []
                    if dietary.get('is_vegan'):
                        flags.append('🌱V')
                    elif dietary.get('is_vegetarian'):
                        flags.append('🥬VG')
                    if dietary.get('is_gluten_free'):
                        flags.append('GF')

                    calories = dietary.get('calories')
                    cal_str = f" ({calories} cal)" if calories else ""

                    flag_str = f" [{', '.join(flags)}]" if flags else ""

                    print(f"         • {name}{cal_str}{flag_str}")


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='Scrape University of Houston dining hall menus.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
    %(prog)s                      # Scrape today's menu
    %(prog)s --date 2026-01-27    # Scrape menu for specific date
    %(prog)s -o ./output          # Save to custom directory
        '''
    )
    parser.add_argument(
        '--date', '-d',
        type=str,
        default=None,
        help='Date to scrape (YYYY-MM-DD format). Defaults to today.'
    )
    parser.add_argument(
        '--output', '-o',
        type=str,
        default='.',
        help='Output directory for JSON file. Defaults to current directory.'
    )
    parser.add_argument(
        '--quiet', '-q',
        action='store_true',
        help='Suppress menu summary output (only show progress).'
    )
    return parser.parse_args()


def main():
    """Main entry point."""
    args = parse_args()

    # Validate date format if provided
    date_str = None
    if args.date:
        try:
            datetime.strptime(args.date, '%Y-%m-%d')
            date_str = args.date
        except ValueError:
            print(f"Error: Invalid date format '{args.date}'. Use YYYY-MM-DD.")
            sys.exit(1)

    scraper = DiningHallScraper()

    try:
        results = scraper.scrape_all(date_str)

        # Save to file
        output_path = scraper.save_results(results, args.output)

        # Print summary unless quiet mode
        if not args.quiet:
            print_menu_summary(results)

        # Check for errors vs. closed locations
        locations = results.get('locations', [])
        has_errors = any(loc.get('error') for loc in locations)
        has_closed = any(loc.get('status') == 'closed' for loc in locations)
        has_data = any(loc.get('meals') for loc in locations)

        if has_errors:
            print("\n⚠️  Some locations had errors. Check the JSON file for details.")
            sys.exit(1)
        elif has_closed and not has_data:
            print("\n⚠️  All locations appear to be closed today.")
            sys.exit(0)
        elif has_closed:
            print("\n✅ Scraping completed! Some locations are closed today.")
        else:
            print("\n✅ Scraping completed successfully!")

    except KeyboardInterrupt:
        print("\n\nScraping interrupted by user.")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
