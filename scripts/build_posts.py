#!/usr/bin/env python3
"""Build static blog pages from content/posts and refresh the sitemap.

Stdlib only. On Windows, from the repository root:

    py -3 scripts\\build_posts.py

Each post is content/posts/YYYY-MM-DD-slug.md with front matter:

    ---
    title: Post title
    description: One or two sentences for the meta description.
    keywords: used laptops, dell latitude
    relatedItemIds:
      - "206754139963"
    ---

The body is a small markdown subset: headings, paragraphs, lists, links, bold,
italic, and inline code. The script writes public/blog/index.html, one HTML file
per post, and updates public/sitemap.xml. It does not call the network.
"""

from __future__ import annotations

import sys

import catalog


def main() -> int:
    try:
        catalog.build_posts()
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
