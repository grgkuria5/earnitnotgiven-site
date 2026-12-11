#!/usr/bin/env python3
"""Tell IndexNow about sitemap URLs whose lastmod changed.

Stdlib only. Run this after the updated site is deployed, so the key file is
already on https://www.earnitnotgiven.com/<key>.txt.

    py -3 scripts\\indexnow.py --dry-run
    py -3 scripts\\indexnow.py

The key lives in data/indexnow-key.txt and is copied to public/<key>.txt.
--dry-run prints the request and does not call the network. A normal run POSTs
the changed URLs to https://api.indexnow.org/indexnow and then records them in
data/indexnow-state.json (that file stays on this PC).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request

import catalog

STATE = catalog.ROOT / 'data' / 'indexnow-state.json'
ENDPOINT = 'https://api.indexnow.org/indexnow'


def unescape(value: str) -> str:
    return value.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')


def sitemap_entries() -> list[tuple[str, str]]:
    path = catalog.ROOT / 'public' / 'sitemap.xml'
    if not path.exists():
        raise ValueError('public/sitemap.xml is missing. Run scripts/update_listings.py first.')
    text = catalog.read_text(path)
    locs = [unescape(value) for value in re.findall(r'<loc>([^<]+)</loc>', text)]
    mods = re.findall(r'<lastmod>([^<]+)</lastmod>', text)
    if len(locs) != len(mods):
        raise ValueError('sitemap.xml has a different number of loc and lastmod tags')
    return list(zip(locs, mods))


def changed_urls(entries: list[tuple[str, str]], previous: dict, submit_all: bool) -> list[str]:
    if submit_all:
        return [loc for loc, _lastmod in entries]
    return [loc for loc, lastmod in entries if previous.get(loc) != lastmod]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Ping IndexNow with changed site URLs.')
    parser.add_argument('--dry-run', action='store_true', help='Print the request and do not call the network')
    parser.add_argument('--all', action='store_true', help='Submit every sitemap URL, not only changed ones')
    args = parser.parse_args(argv)
    try:
        key = catalog.ensure_indexnow_key()
        entries = sitemap_entries()
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    previous = {}
    if STATE.exists():
        try:
            loaded = json.loads(catalog.read_text(STATE))
            if isinstance(loaded, dict):
                previous = {str(url): str(stamp) for url, stamp in loaded.items()}
        except json.JSONDecodeError:
            previous = {}
    urls = changed_urls(entries, previous, args.all)
    payload = {
        'host': 'www.earnitnotgiven.com',
        'key': key,
        'keyLocation': f'{catalog.SITE}/{key}.txt',
        'urlList': urls,
    }
    print(f'{len(urls)} URL(s) of {len(entries)} in the sitemap')
    if not urls:
        print('No changed URLs.')
        return 0
    if args.dry_run:
        preview = dict(payload)
        preview['urlList'] = urls[:8]
        if len(urls) > 8:
            preview['urlList'].append(f'... {len(urls) - 8} more')
        print(json.dumps(preview, indent=2))
        return 0
    for start in range(0, len(urls), 10000):
        batch = dict(payload)
        batch['urlList'] = urls[start : start + 10000]
        request = urllib.request.Request(
            ENDPOINT,
            data=json.dumps(batch).encode('utf-8'),
            headers={'Content-Type': 'application/json; charset=utf-8', 'User-Agent': 'EarnItNotGiven-IndexNow/1.0'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status = response.status
                body = response.read().decode('utf-8', errors='replace')
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', errors='replace')
            print(f'IndexNow returned HTTP {exc.code}: {detail}', file=sys.stderr)
            return 1
        except urllib.error.URLError as exc:
            print(f'IndexNow request failed: {exc.reason}', file=sys.stderr)
            return 1
        if status not in {200, 202}:
            print(f'IndexNow returned HTTP {status}: {body}', file=sys.stderr)
            return 1
        print(f'IndexNow accepted {len(batch["urlList"])} URL(s) with HTTP {status}')
    catalog.write_text(STATE, json.dumps({loc: lastmod for loc, lastmod in entries}, indent=2) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
