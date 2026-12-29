# Reverse Engineering the University of Houston Dining Hall API

A Python CLI that fetches menus for Cougar Woods and Moody Towers from the Dine On Campus API. It prints a summary by dining hall, meal, and station and exports the results to JSON.

> **No longer maintained.** For current menus, visit [UH Dining](https://dineoncampus.com/uh).

## Usage

Run from the repository root with Python 3 on macOS or Linux.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt

python uh_dining_scraper.py
python uh_dining_scraper.py --date 2026-01-27 --quiet
```

| Option | Description |
| --- | --- |
| `-d`, `--date YYYY-MM-DD` | Menu date. Defaults to today. |
| `-o`, `--output DIR` | Existing output directory. Defaults to the current directory. |
| `-q`, `--quiet` | Hide the summary while keeping progress messages. |

## API requests

Base URL is `https://api.dineoncampus.com/v1`. All requests use `GET` with `platform=0`.

| Endpoint | Additional parameter | Returns |
| --- | --- | --- |
| `/locations/all_locations` | `site_id` | Dining locations and IDs |
| `/location/{location_id}/periods` | `date` | Meal periods and IDs |
| `/location/{location_id}/periods/{period_id}` | `date` | Stations and menu items |

## Example output

The script writes `uh_dining_menu_YYYY-MM-DD.json`. The excerpts below use fictional menu data.

**Terminal summary**

```text
📍 Cougar Woods 24/7 Dining Commons
   Date: 2026-01-27
============================================================

   🍽️  Lunch
   ----------------------------------------

      📌 Grill
         • Black Bean Burger (420 cal) [🥬VG]
```

`🥬VG` vegetarian · `🌱V` vegan · `GF` gluten-free

**JSON item** from `locations[].meals[].stations[].items[]`

```json
{
  "name": "Black Bean Burger",
  "portion": "1 burger",
  "dietary_info": {
    "calories": 420,
    "labels": [
      "Vegetarian"
    ],
    "allergens": [
      "Wheat",
      "Milk"
    ],
    "is_vegetarian": true,
    "is_vegan": false,
    "is_gluten_free": false
  }
}
```

## Limitations

If API location discovery fails, the script tries Selenium with Chrome to find location IDs. Direct HTML menu parsing is incomplete, so the JSON file may contain errors and no menu items.
