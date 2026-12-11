#!/usr/bin/env python3
"""Rewrite data/ebay-listings.json from a CSV or JSON file and regenerate the site files that depend on it.

Stdlib only. On Windows:

    py -3 scripts\\update_listings.py data\\ebay-listings.csv

The script fills a blank condition from the title, assigns a category, and drops any
listing whose title contains "catalytic converter" (including item 206759213799).
It rewrites the JSON file, the static /items pages, the Etsy landing pages used by
the product feed, public/feed/products.xml, public/sitemap.xml, and public/robots.txt.

A row that already has condition, category, or listedDate keeps those values.
New rows with no listedDate reuse the date already stored for that itemId, then
--listed-date, then today's date.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Update eBay listings, item pages, the product feed, and the sitemap.')
    parser.add_argument('source', nargs='?', help='CSV or JSON file of listings')
    parser.add_argument('--listed-date', help='YYYY-MM-DD for new rows that do not already have a listed date')
    parser.add_argument('--self-check', action='store_true', help='Run the built-in checks and exit')
    parser.add_argument('--root', help='Site root. Defaults to the repository root.')
    args = parser.parse_args(argv)
    if args.self_check:
        catalog.self_check()
        if not args.source:
            return 0
    if not args.source:
        parser.error('pass a CSV or JSON file, or use --self-check')
    root = Path(args.root).resolve() if args.root else catalog.ROOT
    source = Path(args.source)
    if not source.is_file():
        print(f'File not found: {source}', file=sys.stderr)
        return 1
    try:
        catalog.update_listings(source, args.listed_date, root)
    except (ValueError, OSError, catalog.json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
