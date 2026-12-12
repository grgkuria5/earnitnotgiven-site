"""Shared static-site generator for listings, blog posts, the feed, and the sitemap.

Stdlib only. Scripts in this folder import this module when they are run as files
(`py -3 scripts/update_listings.py ...`), so the scripts directory is on sys.path.
"""

from __future__ import annotations

import csv
import io
import json
import re
import secrets
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = 'https://www.earnitnotgiven.com'
# Same idea as the Astro layout: these pages are static files, so the policy
# is written into the document. JSON-LD is type="application/ld+json" and is not
# executed. Styles live in /catalog.css, so style-src stays 'self'.
PAGE_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
    "img-src 'self' data: https://i.ebayimg.com https://images.printify.com; "
    "connect-src 'self'; form-action 'self'; frame-src 'none'; object-src 'none'; "
    "base-uri 'self'; upgrade-insecure-requests"
)
BUSINESS = 'Earn It Not Given LLC'
FIELD_ORDER = ('itemId', 'title', 'price', 'condition', 'imageUrl', 'url', 'category', 'listedDate')
EXCLUDED_IDS = {'206759213799'}
EXCLUDED_TITLE = re.compile(r'catalytic converter', re.IGNORECASE)
POST_NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})-([a-z0-9-]+)\.md$')
ITEM_FILE = re.compile(r'^(\d+)-.+\.html$')
DATE_TEXT = re.compile(r'^\d{4}-\d{2}-\d{2}$')

CATEGORY_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r'painting|oil on canvas', re.IGNORECASE), 'Art'),
    (re.compile(r'jersey|hoodie|panini|\bfootball\b|\bsoccer\b', re.IGNORECASE), 'Collectibles & Apparel'),
    (re.compile(r'gpib|ieee-488|ieee 488|\bdaq\b|caliper|micrometer|\bzygo\b|national instruments|\badlink\b', re.IGNORECASE), 'Test & Measurement / GPIB'),
    (re.compile(r'toner|laserjet|\bprinter\b', re.IGNORECASE), 'Printers & Toner'),
    (re.compile(r'\blaptop\b|\blatitude\b', re.IGNORECASE), 'Laptops'),
    (re.compile(r'\boptiplex\b|\bprecision\b|\bdesktop\b', re.IGNORECASE), 'Desktops'),
    (re.compile(r'\bcpu\b|processor|heatsink|graphics|firepro|geforce|radeon|\bgpu\b|motherboard|\briser\b|power supply|\bpsu\b|thunderbolt|\bdock\b', re.IGNORECASE), 'Computer Parts'),
    (re.compile(r'gateway|edgemarc|network card|10gbe|\brouter\b|\bsfp\b|\bbrocade\b', re.IGNORECASE), 'Networking'),
]

BRAND_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r'national instruments|\bNI\b', re.IGNORECASE), 'National Instruments'),
    (re.compile(r'\bDell\b', re.IGNORECASE), 'Dell'),
    (re.compile(r'\bHP\b|LaserJet', re.IGNORECASE), 'HP'),
    (re.compile(r'\bIntel\b', re.IGNORECASE), 'Intel'),
    (re.compile(r'\bAMD\b'), 'AMD'),
    (re.compile(r'\bASUS\b', re.IGNORECASE), 'ASUS'),
    (re.compile(r'\bATI\b'), 'ATI'),
    (re.compile(r'\bBrother\b', re.IGNORECASE), 'Brother'),
    (re.compile(r'\bDuracell\b', re.IGNORECASE), 'Duracell'),
    (re.compile(r'\bFowler\b', re.IGNORECASE), 'Fowler'),
    (re.compile(r'\bZygo\b', re.IGNORECASE), 'Zygo'),
    (re.compile(r'\bADLINK\b', re.IGNORECASE), 'ADLINK'),
    (re.compile(r'\bSupermicro\b', re.IGNORECASE), 'Supermicro'),
    (re.compile(r'\bBrocade\b', re.IGNORECASE), 'Brocade'),
    (re.compile(r'\bProline\b', re.IGNORECASE), 'Proline'),
    (re.compile(r'Mitchell\s*&\s*Ness', re.IGNORECASE), 'Mitchell & Ness'),
    (re.compile(r'\bNike\b', re.IGNORECASE), 'Nike'),
    (re.compile(r'\bPanini\b', re.IGNORECASE), 'Panini'),
    (re.compile(r'ICS Electronics', re.IGNORECASE), 'ICS Electronics'),
]

GOOGLE_CATEGORY = {
    'Laptops': 'Electronics > Computers > Laptops',
    'Desktops': 'Electronics > Computers > Desktop Computers',
    'Test & Measurement / GPIB': 'Business & Industrial > Test, Measurement & Inspection',
    'Networking': 'Electronics > Networking',
    'Computer Parts': 'Electronics > Computers > Computer Components',
    'Printers & Toner': 'Electronics > Print, Copy, Scan & Fax',
    'Collectibles & Apparel': 'Apparel & Accessories > Clothing',
    'Art': 'Arts & Entertainment > Hobbies & Creative Arts > Artwork',
    'Other': 'Electronics',
}


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)


def read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8-sig')


def escape(text: str) -> str:
    return (
        str(text)
        .replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('"', '&quot;')
    )


def json_for_script(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    return raw.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


def clip(text: str, limit: int) -> str:
    compact = re.sub(r'\s+', ' ', text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3].rstrip() + '...'


def listing_slug(title: str) -> str:
    text = title.lower().replace('&', ' and ')
    text = re.sub(r'[^a-z0-9]+', '-', text).strip('-')
    if len(text) > 48:
        text = text[:48].rstrip('-')
    return text or 'item'


def item_filename(item_id: str, title: str) -> str:
    return f'{item_id}-{listing_slug(title)}.html'


def item_path(item_id: str, title: str) -> str:
    return f'/items/{item_filename(item_id, title)}'


def etsy_path(item_id: str, title: str) -> str:
    return f'/etsy/{item_filename(item_id, title)}'


def absolute(path: str) -> str:
    if path.startswith('https://') or path.startswith('http://'):
        return path
    return SITE + (path if path.startswith('/') else f'/{path}')


def is_excluded(title: str, item_id: str) -> bool:
    return item_id in EXCLUDED_IDS or bool(EXCLUDED_TITLE.search(title))


def derive_condition(title: str, explicit: str) -> str:
    given = (explicit or '').strip()
    if given:
        return given
    text = title.lower()
    if 'open box' in text:
        return 'Open Box'
    if 'sealed' in text:
        return 'Sealed'
    if 'refurbished' in text:
        return 'Refurbished'
    if 'excellent' in text:
        return 'Excellent'
    if re.search(r'\bnew\b', text):
        return 'New'
    return 'Used'


def assign_category(title: str, explicit: str) -> str:
    given = (explicit or '').strip()
    if given:
        return given
    for pattern, label in CATEGORY_RULES:
        if pattern.search(title):
            return label
    return 'Other'


def detect_brand(title: str) -> str:
    for pattern, brand in BRAND_RULES:
        if pattern.search(title):
            return brand
    return ''


def google_condition(condition: str) -> str:
    name = condition.lower()
    if name in {'new', 'sealed'}:
        return 'new'
    if name == 'refurbished':
        return 'refurbished'
    return 'used'


def schema_condition(condition: str) -> str:
    name = condition.lower()
    if name in {'new', 'sealed'}:
        return 'https://schema.org/NewCondition'
    if name == 'refurbished':
        return 'https://schema.org/RefurbishedCondition'
    return 'https://schema.org/UsedCondition'


def money_number(value: object) -> float:
    text = str(value).strip().replace('$', '').replace(',', '')
    amount = Decimal(text).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return float(amount)


def format_price(value: float) -> str:
    return f'${value:,.2f}'


def load_settings(root: Path = ROOT) -> dict:
    path = root / 'data' / 'settings.json'
    if not path.exists():
        return {'business_name': BUSINESS, 'tagline': '', 'google_site_verification': '', 'sales_email': 'sales@earnitnotgiven.com'}
    data = json.loads(read_text(path))
    return data if isinstance(data, dict) else {}


def verification_code(settings: dict) -> str:
    return re.sub(r'[^\w-]', '', str(settings.get('google_site_verification', '') or ''))


def business_name(settings: dict) -> str:
    name = str(settings.get('business_name', '') or '').strip()
    return name or BUSINESS


def field(row: dict, *names: str) -> str:
    lowered = {str(key).strip().lower(): value for key, value in row.items() if key is not None}
    for name in names:
        key = name.lower()
        if key in lowered and lowered[key] is not None:
            return str(lowered[key]).strip()
    return ''


def parse_front_matter(text: str) -> tuple[dict, str]:
    normalized = text.replace('\r\n', '\n').replace('\r', '\n')
    if not normalized.startswith('---'):
        raise ValueError('missing front matter')
    end = normalized.find('\n---', 3)
    if end == -1:
        raise ValueError('front matter is not closed')
    raw = normalized[3:end]
    body = normalized[end + 4 :].lstrip('\n')
    meta: dict[str, object] = {}
    current_list: str | None = None
    for line in raw.split('\n'):
        if not line.strip():
            continue
        if re.match(r'^\s*-\s+', line):
            if current_list is None:
                continue
            value = line.split('-', 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]
            values = meta.setdefault(current_list, [])
            if isinstance(values, list):
                values.append(value)
            continue
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if value == '':
            current_list = key
            meta[key] = []
        else:
            current_list = None
            meta[key] = value
    return meta, body


def markdown_to_html(source: str) -> str:
    lines = source.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    html: list[str] = []
    paragraph: list[str] = []
    list_tag: str | None = None
    seen_h2 = False

    def inline(text: str) -> str:
        safe = escape(text)

        def code(match: re.Match[str]) -> str:
            return f'<code>{match.group(1)}</code>'

        def link(match: re.Match[str]) -> str:
            label, href = match.group(1), match.group(2)
            allowed = href.startswith('https://') or href.startswith('http://') or (href.startswith('/') and not href.startswith('//'))
            if not allowed:
                return match.group(0)
            external = href.startswith('http')
            rel = ' rel="noopener noreferrer"' if external else ''
            target = ' target="_blank"' if external else ''
            return f'<a href="{href}"{rel}{target}>{label}</a>'

        safe = re.sub(r'`([^`]+)`', code, safe)
        safe = re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', link, safe)
        safe = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', safe)
        safe = re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)', r'<em>\1</em>', safe)
        return safe

    def flush_paragraph() -> None:
        if paragraph:
            html.append(f'<p>{inline(" ".join(paragraph))}</p>')
            paragraph.clear()

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            html.append(f'</{list_tag}>')
            list_tag = None

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            close_list()
            continue
        heading = re.match(r'^(#{1,3})\s+(.*)$', stripped)
        if heading:
            flush_paragraph()
            close_list()
            level = len(heading.group(1))
            tag = 'h2' if level < 3 or not seen_h2 else 'h3'
            if tag == 'h2':
                seen_h2 = True
            html.append(f'<{tag}>{inline(heading.group(2))}</{tag}>')
            continue
        bullet = re.match(r'^[-*]\s+(.*)$', stripped)
        if bullet:
            flush_paragraph()
            if list_tag != 'ul':
                close_list()
                html.append('<ul>')
                list_tag = 'ul'
            html.append(f'<li>{inline(bullet.group(1))}</li>')
            continue
        numbered = re.match(r'^\d+\.\s+(.*)$', stripped)
        if numbered:
            flush_paragraph()
            if list_tag != 'ol':
                close_list()
                html.append('<ol>')
                list_tag = 'ol'
            html.append(f'<li>{inline(numbered.group(1))}</li>')
            continue
        close_list()
        paragraph.append(stripped)
    flush_paragraph()
    close_list()
    return '\n'.join(html)


def shell(settings: dict, title: str, description: str, path: str, body: str, json_ld: object | None, current: str, image: str, og_type: str) -> str:
    full_title = title if 'Earn It Not Given' in title else f'{title} · Earn It Not Given'
    canonical = absolute(path)
    image_url = absolute(image or '/images/og.png')
    code = verification_code(settings)
    name = business_name(settings)
    email = str(settings.get('sales_email', '') or 'sales@earnitnotgiven.com')
    year = date.today().year
    ld = f'<script type="application/ld+json">{json_for_script(json_ld)}</script>' if json_ld else ''

    def nav(href: str, label: str, key: str) -> str:
        current_attr = ' aria-current="page"' if key == current else ''
        return f'<a href="{href}"{current_attr}>{label}</a>'

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="referrer" content="strict-origin-when-cross-origin">
  <meta http-equiv="Content-Security-Policy" content="{PAGE_CSP}">
  <title>{escape(full_title)}</title>
  <meta name="description" content="{escape(description)}">
  <link rel="canonical" href="{escape(canonical)}">
  <meta property="og:title" content="{escape(full_title)}">
  <meta property="og:description" content="{escape(description)}">
  <meta property="og:type" content="{escape(og_type)}">
  <meta property="og:url" content="{escape(canonical)}">
  <meta property="og:image" content="{escape(image_url)}">
  <meta property="og:site_name" content="Earn It Not Given">
  <meta name="twitter:card" content="summary_large_image">
  <!-- Search Console: paste the code into google_site_verification in data/settings.json -->
  <meta name="google-site-verification" content="{escape(code)}">
  <link rel="icon" href="/favicon-32.png" type="image/png">
  <link rel="stylesheet" href="/catalog.css">
  {ld}
</head>
<body>
  <a class="skip" href="#main">Skip to content</a>
  <header class="site-header">
    <div class="wrap bar">
      <a class="logo" href="/"><img src="/images/logo-mark.png" alt="Earn It Not Given" width="64" height="52"></a>
      <nav aria-label="Primary">
        {nav('/test-equipment', 'Test equipment', 'test')}
        {nav('/designs', 'Designs', 'designs')}
        {nav('/shop', 'Shop', 'shop')}
        {nav('/blog', 'Blog', 'blog')}
      </nav>
    </div>
  </header>
  <main id="main">
{body}
  </main>
  <footer class="site-footer">
    <div class="wrap">
      <p><strong>{escape(name)}</strong></p>
      <p class="muted">Palo Alto, CA. Hand-tested electronics and print-on-demand designs.</p>
      <p class="footer-links"><a href="/test-equipment">Test equipment</a> <a href="/blog">Blog</a> <a href="/contact">Contact</a> <a href="/privacy">Privacy</a></p>
      <p><a href="mailto:{escape(email)}">{escape(email)}</a></p>
      <p class="muted">© {year} {escape(name)}</p>
    </div>
  </footer>
</body>
</html>
'''


def load_source(path: Path) -> list[dict]:
    text = read_text(path)
    stripped = text.lstrip()
    if path.suffix.lower() == '.json' or stripped.startswith('{') or stripped.startswith('['):
        data = json.loads(text)
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            rows = data.get('listings') or data.get('products') or []
        else:
            rows = []
        if not isinstance(rows, list):
            raise ValueError('JSON listings must be an array, or an object with a listings array')
        return [row for row in rows if isinstance(row, dict)]
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or 'itemId' not in reader.fieldnames and 'item_id' not in reader.fieldnames:
        raise ValueError('CSV must include an itemId column')
    return list(reader)


def existing_listed_dates(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError:
        return {}
    rows = data if isinstance(data, list) else data.get('listings', []) if isinstance(data, dict) else []
    found: dict[str, str] = {}
    if not isinstance(rows, list):
        return found
    for row in rows:
        if not isinstance(row, dict):
            continue
        item_id = str(row.get('itemId', '')).strip()
        listed = str(row.get('listedDate', '')).strip()
        if item_id and DATE_TEXT.fullmatch(listed):
            found[item_id] = listed
    return found


def normalize_listings(rows: list[dict], listed_date: str | None, previous: dict[str, str]) -> tuple[list[dict], int]:
    today = listed_date or date.today().isoformat()
    if not DATE_TEXT.fullmatch(today):
        raise ValueError('--listed-date must be YYYY-MM-DD')
    normalized: list[dict] = []
    seen: set[str] = set()
    skipped = 0
    errors: list[str] = []
    for index, row in enumerate(rows, start=1):
        item_id = field(row, 'itemId', 'item_id', 'item id')
        title = field(row, 'title')
        if is_excluded(title, item_id):
            skipped += 1
            continue
        price_text = field(row, 'price')
        image = field(row, 'imageUrl', 'image', 'image_url')
        if not re.fullmatch(r'\d{9,}', item_id):
            errors.append(f'row {index}: itemId must be the eBay item number')
            continue
        if item_id in seen:
            errors.append(f'row {index}: duplicate itemId {item_id}')
            continue
        if not title:
            errors.append(f'row {index}: title is empty')
            continue
        try:
            price = money_number(price_text)
        except Exception:
            errors.append(f'row {index}: price is not a USD amount')
            continue
        if price < 0:
            errors.append(f'row {index}: price is negative')
            continue
        if image and not image.startswith('https://'):
            errors.append(f'row {index}: imageUrl must be an https URL')
            continue
        listed = field(row, 'listedDate', 'listed_date')
        if listed and not DATE_TEXT.fullmatch(listed):
            errors.append(f'row {index}: listedDate must be YYYY-MM-DD')
            continue
        seen.add(item_id)
        normalized.append({
            'itemId': item_id,
            'title': re.sub(r'\s+', ' ', title).strip(),
            'price': price,
            'condition': derive_condition(title, field(row, 'condition')),
            'imageUrl': image,
            'url': f'https://www.ebay.com/itm/{item_id}',
            'category': assign_category(title, field(row, 'category')),
            'listedDate': listed or previous.get(item_id) or today,
        })
    if errors:
        raise ValueError('\n'.join(errors))
    return normalized, skipped


def display_titles(rows: list[dict]) -> dict[str, str]:
    counts = Counter(row['title'] for row in rows)
    titles: dict[str, str] = {}
    for row in rows:
        title = row['title']
        if counts[title] > 1:
            title = f"{title} ({row['itemId']})"
        titles[row['itemId']] = title
    return titles


def meta_description(row: dict) -> str:
    return clip(
        f"{row['title']} for {format_price(row['price'])}. Condition: {row['condition']}. Category: {row['category']}. Item {row['itemId']}. Checkout is on eBay.",
        300,
    )


def product_json_ld(row: dict, path: str, description: str) -> dict:
    offer_url = row['url']
    image = row['imageUrl'] or absolute('/images/og.png')
    payload: dict = {
        '@context': 'https://schema.org',
        '@type': 'Product',
        'name': row['title'],
        'description': description,
        'sku': row['itemId'],
        'category': row['category'],
        'image': image,
        'offers': {
            '@type': 'Offer',
            'url': offer_url,
            'priceCurrency': 'USD',
            'price': f"{row['price']:.2f}",
            'availability': 'https://schema.org/InStock',
            'itemCondition': schema_condition(row['condition']),
        },
    }
    brand = detect_brand(row['title'])
    if brand:
        payload['brand'] = {'@type': 'Brand', 'name': brand}
    return payload


def render_item_page(settings: dict, row: dict, heading: str) -> str:
    description = meta_description(row)
    path = item_path(row['itemId'], row['title'])
    image = row['imageUrl']
    photo = (
        f'<img src="{escape(image)}" alt="{escape(row["title"])}" width="800" height="600">'
        if image
        else '<div class="ph">No photo</div>'
    )
    body = f'''    <div class="wrap">
      <nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> <a href="/test-equipment">Test Equipment &amp; Electronics</a> <span>{escape(heading)}</span></nav>
      <article class="product">
        <div>{photo}</div>
        <div>
          <p class="eyebrow">{escape(row['category'])}</p>
          <h1>{escape(heading)}</h1>
          <p class="muted">{escape(row['condition'])}</p>
          <p class="price">{escape(format_price(row['price']))}</p>
          <p><a class="btn" href="{escape(row['url'])}" rel="noopener noreferrer" target="_blank">Buy on eBay</a></p>
          <p class="muted">The price is the eBay listing price in US dollars. Checkout stays on eBay.</p>
        </div>
      </article>
    </div>'''
    return shell(settings, heading, description, path, body, product_json_ld(row, path, description), 'test', image or '/images/og.png', 'product')


def write_item_pages(root: Path, settings: dict, rows: list[dict]) -> None:
    folder = root / 'public' / 'items'
    folder.mkdir(parents=True, exist_ok=True)
    titles = display_titles(rows)
    keep: set[str] = set()
    for row in rows:
        filename = item_filename(row['itemId'], row['title'])
        keep.add(filename)
        write_text(folder / filename, render_item_page(settings, row, titles[row['itemId']]))
    for path in folder.glob('*.html'):
        if path.name not in keep:
            path.unlink()


def load_etsy(root: Path) -> list[dict]:
    path = root / 'data' / 'etsy-products.json'
    if not path.exists():
        return []
    data = json.loads(read_text(path))
    rows = data.get('products', []) if isinstance(data, dict) else data
    return [row for row in rows if isinstance(row, dict)]


def etsy_stamp(root: Path) -> str:
    path = root / 'data' / 'etsy-products.json'
    if not path.exists():
        return ''
    data = json.loads(read_text(path))
    if not isinstance(data, dict):
        return ''
    raw = str(data.get('fetched_at', ''))[:10]
    return raw if DATE_TEXT.fullmatch(raw) else ''


def render_etsy_page(settings: dict, row: dict) -> str | None:
    title = str(row.get('title', '')).strip()
    item_id = str(row.get('etsy_listing_id', '')).strip()
    url = str(row.get('etsy_url', '')).strip()
    price = row.get('from_price_usd')
    image = str(row.get('image', '')).strip()
    if not title or not re.fullmatch(r'\d{5,}', item_id) or not url.startswith('https://'):
        return None
    if not isinstance(price, (int, float)):
        return None
    amount = float(price)
    path = etsy_path(item_id, title)
    kind = str(row.get('subcategory') or row.get('category') or 'design').replace('-', ' ')
    description = clip(f'{title} From {format_price(amount)} on Etsy. Print on demand from Earn It Not Given LLC.', 300)
    photo = f'<img src="{escape(image)}" alt="{escape(title)}" width="800" height="600">' if image.startswith('https://') else '<div class="ph">No photo</div>'
    ai = '<p class="muted">Made with AI assistance.</p>' if row.get('ai_assisted') is True else ''
    json_ld = {
        '@context': 'https://schema.org',
        '@type': 'Product',
        'name': title,
        'description': description,
        'sku': item_id,
        'image': image if image.startswith('https://') else absolute('/images/og.png'),
        'brand': {'@type': 'Brand', 'name': BUSINESS},
        'offers': {
            '@type': 'Offer',
            'url': url,
            'priceCurrency': 'USD',
            'price': f'{amount:.2f}',
            'availability': 'https://schema.org/InStock',
            'itemCondition': 'https://schema.org/NewCondition',
        },
    }
    body = f'''    <div class="wrap">
      <nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> <a href="/designs">Designs</a> <span>{escape(title)}</span></nav>
      <article class="product">
        <div>{photo}</div>
        <div>
          <p class="eyebrow">Print on demand</p>
          <h1>{escape(title)}</h1>
          <p class="muted">{escape(kind.title())} · New</p>
          <p class="price">From {escape(format_price(amount))}</p>
          {ai}
          <p><a class="btn" href="{escape(url)}" rel="noopener noreferrer" target="_blank">Buy on Etsy</a></p>
          <p class="muted">The from-price is the Etsy listing price in US dollars. Checkout stays on Etsy.</p>
        </div>
      </article>
    </div>'''
    return shell(settings, title, description, path, body, json_ld, 'designs', image or '/images/og.png', 'product')


def write_etsy_pages(root: Path, settings: dict) -> list[dict]:
    folder = root / 'public' / 'etsy'
    folder.mkdir(parents=True, exist_ok=True)
    written: list[dict] = []
    keep: set[str] = set()
    for row in load_etsy(root):
        page = render_etsy_page(settings, row)
        if page is None:
            continue
        item_id = str(row.get('etsy_listing_id', '')).strip()
        title = str(row.get('title', '')).strip()
        filename = item_filename(item_id, title)
        keep.add(filename)
        write_text(folder / filename, page)
        written.append(row)
    for path in folder.glob('*.html'):
        if path.name not in keep:
            path.unlink()
    return written


def feed_items(rows: list[dict], etsy_rows: list[dict]) -> str:
    chunks: list[str] = []
    for row in rows:
        if not str(row.get('imageUrl', '')).startswith('https://'):
            continue
        brand = detect_brand(row['title']) or BUSINESS
        link = absolute(item_path(row['itemId'], row['title']))
        chunks.append(
            '    <item>\n'
            f'      <g:id>{escape("ebay-" + row["itemId"])}</g:id>\n'
            f'      <g:title>{escape(clip(row["title"], 150))}</g:title>\n'
            f'      <g:description>{escape(meta_description(row))}</g:description>\n'
            f'      <g:link>{escape(link)}</g:link>\n'
            f'      <g:image_link>{escape(row["imageUrl"])}</g:image_link>\n'
            '      <g:availability>in_stock</g:availability>\n'
            f'      <g:price>{row["price"]:.2f} USD</g:price>\n'
            f'      <g:condition>{google_condition(row["condition"])}</g:condition>\n'
            f'      <g:brand>{escape(brand)}</g:brand>\n'
            '      <g:identifier_exists>no</g:identifier_exists>\n'
            f'      <g:google_product_category>{escape(GOOGLE_CATEGORY.get(row["category"], "Electronics"))}</g:google_product_category>\n'
            '    </item>'
        )
    for row in etsy_rows:
        title = str(row.get('title', '')).strip()
        item_id = str(row.get('etsy_listing_id', '')).strip()
        image = str(row.get('image', '')).strip()
        price = row.get('from_price_usd')
        if not title or not image.startswith('https://') or not isinstance(price, (int, float)):
            continue
        link = absolute(etsy_path(item_id, title))
        kind = str(row.get('category', '')).lower()
        taxonomy = 'Arts & Entertainment > Hobbies & Creative Arts > Artwork' if 'art' in kind else 'Apparel & Accessories > Clothing'
        extra = ''
        if kind == 'clothing':
            extra = '      <g:age_group>adult</g:age_group>\n      <g:gender>unisex</g:gender>\n'
        chunks.append(
            '    <item>\n'
            f'      <g:id>{escape("etsy-" + item_id)}</g:id>\n'
            f'      <g:title>{escape(clip(title, 150))}</g:title>\n'
            f'      <g:description>{escape(clip(title + " Print on demand from Earn It Not Given LLC. Checkout is on Etsy.", 5000))}</g:description>\n'
            f'      <g:link>{escape(link)}</g:link>\n'
            f'      <g:image_link>{escape(image)}</g:image_link>\n'
            '      <g:availability>in_stock</g:availability>\n'
            f'      <g:price>{float(price):.2f} USD</g:price>\n'
            '      <g:condition>new</g:condition>\n'
            f'      <g:brand>{escape(BUSINESS)}</g:brand>\n'
            '      <g:identifier_exists>no</g:identifier_exists>\n'
            f'      <g:google_product_category>{escape(taxonomy)}</g:google_product_category>\n'
            f'{extra}'
            '    </item>'
        )
    return '\n'.join(chunks)


def write_feed(root: Path, settings: dict, rows: list[dict], etsy_rows: list[dict]) -> None:
    name = business_name(settings)
    tagline = str(settings.get('tagline', '') or 'Listings from Earn It Not Given LLC.')
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0">\n'
        '  <channel>\n'
        f'    <title>{escape(name)}</title>\n'
        f'    <link>{SITE}/</link>\n'
        f'    <description>{escape(tagline)} eBay and Etsy listings.</description>\n'
        f'{feed_items(rows, etsy_rows)}\n'
        '  </channel>\n'
        '</rss>\n'
    )
    write_text(root / 'public' / 'feed' / 'products.xml', body)


def write_robots(root: Path) -> None:
    write_text(
        root / 'public' / 'robots.txt',
        'User-agent: *\n'
        'Allow: /\n'
        'Disallow: /admin\n'
        'Disallow: /admin/\n'
        '\n'
        f'Sitemap: {SITE}/sitemap.xml\n',
    )


def truthy(value: object) -> bool:
    return str(value).strip().lower() in {'true', 'yes', '1'}


def static_page_paths(root: Path) -> list[str]:
    pages = root / 'src' / 'pages'
    found: list[str] = []
    if not pages.exists():
        return found
    for path in pages.rglob('*.astro'):
        rel = path.relative_to(pages).as_posix()
        if rel.startswith('admin') or '[' in rel or rel == '404.astro':
            continue
        if rel == 'index.astro':
            found.append('/')
        elif rel.endswith('/index.astro'):
            found.append('/' + rel[: -len('/index.astro')])
        else:
            found.append('/' + rel[: -len('.astro')])
    return found


def shop_paths(root: Path) -> list[str]:
    path = root / 'data' / 'categories.json'
    if not path.exists():
        return []
    data = json.loads(read_text(path))
    found: list[str] = []

    def walk(nodes: object) -> None:
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get('kind') != 'link' and node.get('id'):
                found.append('/shop/' + str(node['id']))
            walk(node.get('children') or [])

    walk(data.get('categories') if isinstance(data, dict) else [])
    return found


def content_pages(root: Path) -> list[tuple[str, str]]:
    pages: list[tuple[str, str]] = []
    products = root / 'src' / 'content' / 'products'
    if products.exists():
        for path in sorted(products.glob('*.md')):
            meta, _body = parse_front_matter(read_text(path))
            if truthy(meta.get('sample')) or truthy(meta.get('draft')):
                continue
            pages.append((f'/product/{path.stem}', ''))
    guides = root / 'src' / 'content' / 'guides'
    if guides.exists():
        for path in sorted(guides.glob('*.md')):
            meta, _body = parse_front_matter(read_text(path))
            if 'draft' not in meta or truthy(meta.get('draft')):
                continue
            posted = str(meta.get('date', ''))
            pages.append((f'/guides/{path.stem}', posted if DATE_TEXT.fullmatch(posted) else ''))
    return pages


def newest(*dates: str) -> str:
    valid = [value for value in dates if DATE_TEXT.fullmatch(value or '')]
    return max(valid) if valid else date.today().isoformat()


def write_sitemap(root: Path, listings: list[dict] | None = None) -> None:
    if listings is None:
        path = root / 'data' / 'ebay-listings.json'
        listings = []
        if path.exists():
            data = json.loads(read_text(path))
            if isinstance(data, list):
                listings = [row for row in data if isinstance(row, dict)]
    by_id = {str(row.get('itemId', '')): str(row.get('listedDate', '')) for row in listings}
    post_dates: list[str] = []
    posts_dir = root / 'content' / 'posts'
    if posts_dir.exists():
        for path in posts_dir.glob('*.md'):
            match = POST_NAME.match(path.name)
            if match:
                post_dates.append(match.group(1))
    stamp = newest(*(list(by_id.values()) + post_dates + [etsy_stamp(root)]))
    entries: dict[str, str] = {}
    for path in static_page_paths(root) + shop_paths(root) + ['/feed.xml', '/feed/products.xml']:
        entries[absolute(path)] = stamp
    for path, posted in content_pages(root):
        entries[absolute(path)] = posted or stamp
    items_dir = root / 'public' / 'items'
    if items_dir.exists():
        for path in items_dir.glob('*.html'):
            match = ITEM_FILE.match(path.name)
            if not match:
                continue
            entries[absolute(f'/items/{path.name}')] = by_id.get(match.group(1)) or stamp
            entries[absolute(f'/ebay/{match.group(1)}')] = by_id.get(match.group(1)) or stamp
    etsy_dir = root / 'public' / 'etsy'
    etsy_date = etsy_stamp(root) or stamp
    if etsy_dir.exists():
        for path in etsy_dir.glob('*.html'):
            entries[absolute(f'/etsy/{path.name}')] = etsy_date
    blog_dir = root / 'public' / 'blog'
    if blog_dir.exists():
        for path in blog_dir.glob('*.html'):
            if path.name == 'index.html':
                entries[absolute('/blog')] = newest(*post_dates) if post_dates else stamp
                continue
            match = POST_NAME.match(path.name.replace('.html', '.md'))
            entries[absolute(f'/blog/{path.name}')] = match.group(1) if match else stamp
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc in sorted(entries):
        lines.append('  <url>')
        lines.append(f'    <loc>{escape(loc)}</loc>')
        lines.append(f'    <lastmod>{entries[loc]}</lastmod>')
        lines.append('  </url>')
    lines.append('</urlset>')
    lines.append('')
    write_text(root / 'public' / 'sitemap.xml', '\n'.join(lines))


def ensure_indexnow_key(root: Path = ROOT) -> str:
    pointer = root / 'data' / 'indexnow-key.txt'
    key = read_text(pointer).strip() if pointer.exists() else ''
    if not re.fullmatch(r'[a-f0-9]{32}', key):
        key = secrets.token_hex(16)
        write_text(pointer, key)
        # write_text adds nothing extra; rewrite without a newline. IndexNow wants the key only.
        pointer.write_bytes(key.encode('ascii'))
    public = root / 'public' / f'{key}.txt'
    public.write_bytes(key.encode('ascii'))
    for path in (root / 'public').glob('*.txt'):
        if path.name == f'{key}.txt' or path.name == 'robots.txt':
            continue
        stem = path.stem
        if re.fullmatch(r'[a-f0-9]{32}', stem) and path.read_text(encoding='utf-8').strip() == stem:
            path.unlink()
    return key


def update_listings(source: Path, listed_date: str | None = None, root: Path = ROOT) -> list[dict]:
    settings = load_settings(root)
    destination = root / 'data' / 'ebay-listings.json'
    rows, skipped = normalize_listings(load_source(source), listed_date, existing_listed_dates(destination))
    payload = [{key: row[key] for key in FIELD_ORDER} for row in rows]
    write_text(destination, json.dumps(payload, indent=2, ensure_ascii=False) + '\n')
    write_item_pages(root, settings, rows)
    etsy_rows = write_etsy_pages(root, settings)
    write_feed(root, settings, rows, etsy_rows)
    write_robots(root)
    write_sitemap(root, rows)
    ensure_indexnow_key(root)
    counts = Counter(row['category'] for row in rows)
    print(f'Wrote {len(rows)} listings to data/ebay-listings.json')
    print(f'Skipped {skipped} excluded listing(s)')
    for label, count in sorted(counts.items()):
        print(f'  {count:3}  {label}')
    return rows


def related_ids(meta: dict) -> list[str]:
    raw = meta.get('relatedItemIds', meta.get('related', ''))
    if isinstance(raw, list):
        values = raw
    else:
        values = re.split(r'[\s,]+', str(raw or ''))
    found: list[str] = []
    for value in values:
        item_id = str(value).strip().strip('"').strip("'")
        if re.fullmatch(r'\d{9,}', item_id) and item_id not in found:
            found.append(item_id)
    return found


def keyword_text(meta: dict) -> str:
    raw = meta.get('keywords', '')
    if isinstance(raw, list):
        return ', '.join(str(value) for value in raw if str(value).strip())
    return str(raw or '').strip()


def pretty_date(value: str) -> str:
    parsed = datetime.strptime(value, '%Y-%m-%d')
    return f'{parsed.strftime("%B")} {parsed.day}, {parsed.year}'


def load_listing_index(root: Path) -> dict[str, dict]:
    path = root / 'data' / 'ebay-listings.json'
    if not path.exists():
        return {}
    data = json.loads(read_text(path))
    rows = data if isinstance(data, list) else []
    return {str(row.get('itemId', '')): row for row in rows if isinstance(row, dict)}


def render_post(settings: dict, meta: dict, body_md: str, posted: str, listings: dict[str, dict]) -> str:
    title = str(meta.get('title', '')).strip()
    description = clip(str(meta.get('description', '')).strip() or title, 300)
    keywords = keyword_text(meta)
    prose = markdown_to_html(body_md)
    related_html: list[str] = []
    mentions: list[dict] = []
    for item_id in related_ids(meta):
        row = listings.get(item_id)
        if not row:
            print(f'warning: related item {item_id} is not in data/ebay-listings.json')
            continue
        path = item_path(item_id, row['title'])
        related_html.append(
            f'<li><a href="{escape(path)}">{escape(row["title"])}</a> <span class="muted">{escape(format_price(float(row["price"])))}</span></li>'
        )
        mentions.append({'@type': 'Product', 'name': row['title'], 'url': absolute(path)})
    related_block = ''
    if related_html:
        related_block = '<h2>Related listings</h2>\n<ul>\n' + '\n'.join(related_html) + '\n</ul>'
    keyword_meta = f'<meta name="keywords" content="{escape(keywords)}">' if keywords else ''
    article: dict = {
        '@context': 'https://schema.org',
        '@type': 'Article',
        'headline': title,
        'description': description,
        'datePublished': posted,
        'dateModified': posted,
        'author': {'@type': 'Organization', 'name': business_name(settings)},
        'publisher': {
            '@type': 'Organization',
            'name': business_name(settings),
            'logo': {'@type': 'ImageObject', 'url': absolute('/images/logo-500.png')},
        },
        'mainEntityOfPage': absolute(f'/blog/{posted}-{listing_slug(title)}.html') if False else '',
        'image': absolute('/images/og.png'),
    }
    if keywords:
        article['keywords'] = keywords
    if mentions:
        article['mentions'] = mentions
    article.pop('mainEntityOfPage')
    body = f'''    <div class="wrap post">
      <nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a> <a href="/blog">Blog</a> <span>{escape(title)}</span></nav>
      <article>
        <p class="eyebrow">From the shop</p>
        <h1>{escape(title)}</h1>
        <p class="muted"><time datetime="{escape(posted)}">{escape(pretty_date(posted))}</time></p>
        <div class="prose">
{prose}
        </div>
        {related_block}
      </article>
    </div>'''
    # mainEntityOfPage is filled by the caller once the filename is known. Placeholder removed above.
    return body, article, description, keyword_meta  # type: ignore[return-value]


def build_posts(root: Path = ROOT) -> int:
    settings = load_settings(root)
    posts_dir = root / 'content' / 'posts'
    posts_dir.mkdir(parents=True, exist_ok=True)
    listings = load_listing_index(root)
    blog_dir = root / 'public' / 'blog'
    blog_dir.mkdir(parents=True, exist_ok=True)
    posts: list[dict] = []
    keep = {'index.html'}
    for path in sorted(posts_dir.glob('*.md')):
        match = POST_NAME.match(path.name)
        if not match:
            raise ValueError(f'{path.name} must be named YYYY-MM-DD-slug.md using lowercase letters, numbers, and hyphens')
        posted, slug = match.group(1), match.group(2)
        meta, body_md = parse_front_matter(read_text(path))
        title = str(meta.get('title', '')).strip()
        if not title:
            raise ValueError(f'{path.name} is missing a title')
        description = str(meta.get('description', '')).strip()
        if not description:
            raise ValueError(f'{path.name} is missing a description')
        body, article, _description, keyword_meta = render_post(settings, meta, body_md, posted, listings)
        filename = f'{posted}-{slug}.html'
        page_path = f'/blog/{filename}'
        article['mainEntityOfPage'] = absolute(page_path)
        keywords = keyword_text(meta)
        page = shell(settings, title, clip(description, 300), page_path, body, article, 'blog', '/images/og.png', 'article')
        if keyword_meta:
            page = page.replace('<meta name="description"', f'{keyword_meta}\n  <meta name="description"', 1)
        write_text(blog_dir / filename, page)
        keep.add(filename)
        posts.append({'title': title, 'description': description, 'date': posted, 'path': page_path, 'filename': filename})
    posts.sort(key=lambda post: post['date'], reverse=True)
    cards = []
    for post in posts:
        cards.append(
            '<article class="post-card">'
            f'<p class="muted"><time datetime="{escape(post["date"])}">{escape(pretty_date(post["date"]))}</time></p>'
            f'<h2><a href="{escape(post["path"])}">{escape(post["title"])}</a></h2>'
            f'<p>{escape(post["description"])}</p>'
            '</article>'
        )
    listing = '\n'.join(cards) if cards else '<p>No posts yet. Add a markdown file under content/posts and run the build.</p>'
    index_ld = {
        '@context': 'https://schema.org',
        '@type': 'Blog',
        'name': f'{business_name(settings)} blog',
        'url': absolute('/blog'),
        'blogPost': [
            {'@type': 'BlogPosting', 'headline': post['title'], 'url': absolute(post['path']), 'datePublished': post['date']}
            for post in posts
        ],
    }
    index_body = f'''    <div class="wrap post">
      <p class="eyebrow">From the shop</p>
      <h1>Blog</h1>
      <p class="muted">Notes on the gear and the designs. Each post is a static page.</p>
      <div class="post-list">
{listing}
      </div>
    </div>'''
    write_text(
        blog_dir / 'index.html',
        shell(settings, 'Blog', 'Notes from Earn It Not Given LLC on test equipment, computers, and designs.', '/blog', index_body, index_ld, 'blog', '/images/og.png', 'website'),
    )
    for path in blog_dir.glob('*.html'):
        if path.name not in keep:
            path.unlink()
    write_sitemap(root)
    ensure_indexnow_key(root)
    print(f'Wrote {len(posts)} blog post(s) to public/blog')
    return len(posts)


def self_check() -> None:
    assert derive_condition('HP 49A Toner NEW SEALED', '') == 'Sealed'
    assert derive_condition('Dell Latitude in excellent Tested', '') == 'Excellent'
    assert derive_condition('Intel Heatsink Tested', '') == 'Used'
    assert derive_condition('Riser Open Box', '') == 'Open Box'
    assert derive_condition('EdgeMarc Gateway New', '') == 'New'
    assert derive_condition('Refurbished dock', '') == 'Refurbished'
    assert derive_condition('plain battery', '') == 'Used'
    assert derive_condition('Cable new', '') == 'New'
    assert derive_condition('keep me', 'Brand New') == 'Brand New'
    assert assign_category('Dell Latitude 7410 Laptop', '') == 'Laptops'
    assert assign_category('Dell OptiPlex 7020 Plus', '') == 'Desktops'
    assert assign_category('Dell Precision 3660 Tower Desktop', '') == 'Desktops'
    assert assign_category('National Instruments NI PCI-GPIB', '') == 'Test & Measurement / GPIB'
    assert assign_category('Zygo Laser Micrometer', '') == 'Test & Measurement / GPIB'
    assert assign_category('Fowler Dial Caliper', '') == 'Test & Measurement / GPIB'
    assert assign_category('ADLINK GPIB', '') == 'Test & Measurement / GPIB'
    assert assign_category('Dell PowerEdge Riser Card', '') == 'Computer Parts'
    assert assign_category('Dell Network Server Power Supply', '') == 'Computer Parts'
    assert assign_category('ASUS GeForce Graphics Card', '') == 'Computer Parts'
    assert assign_category('Intel Core i5 CPU Processor', '') == 'Computer Parts'
    assert assign_category('Thunderbolt Smart Dock', '') == 'Computer Parts'
    assert assign_category('AT&T EdgeMarc Gateway', '') == 'Networking'
    assert assign_category('Supermicro Network Card', '') == 'Networking'
    assert assign_category('Proline SFP Cable', '') == 'Networking'
    assert assign_category('Brocade Router', '') == 'Networking'
    assert assign_category('Brother TN-450 Toner', '') == 'Printers & Toner'
    assert assign_category('HP LaserJet Printer', '') == 'Printers & Toner'
    assert assign_category('Nike Soccer Hoodie', '') == 'Collectibles & Apparel'
    assert assign_category('Panini Football', '') == 'Collectibles & Apparel'
    assert assign_category('Original Oil Painting Canvas', '') == 'Art'
    assert assign_category('Duracell Batteries', '') == 'Other'
    assert assign_category('Bento Box Set', '') == 'Other'
    assert assign_category('keep', 'Laptops') == 'Laptops'
    assert is_excluded('Scrap Catalytic Converter - Scrap Metal', '206759213799')
    assert is_excluded('Catalytic Converter', '123456789')
    assert not is_excluded('Dell Latitude', '206754139963')
    assert listing_slug('AT&T Edgewater EdgeMarc') == 'at-and-t-edgewater-edgemarc'
    assert listing_slug('HP 49A Q5949A Black LaserJet Toner Cartridge NEW SEALED') == 'hp-49a-q5949a-black-laserjet-toner-cartridge-new'
    assert listing_slug('ICS Electronics 488-PCI GPIB IEEE-488 PCI Interface Controller Card Tested') == 'ics-electronics-488-pci-gpib-ieee-488-pci-interf'
    assert listing_slug('***') == 'item'
    assert len(listing_slug('word ' * 30)) <= 48
    html = markdown_to_html('Hello **bold** and [shop](/shop).\n\n- one\n- two\n')
    assert '<strong>bold</strong>' in html
    assert 'href="/shop"' in html
    assert '<li>one</li>' in html
    assert '<script' not in markdown_to_html('<script>alert(1)</script>')
    rows, skipped = normalize_listings(
        [{'itemId': '206759213799', 'title': 'Scrap Catalytic Converter', 'price': '10', 'condition': '', 'imageUrl': 'https://example.com/a.jpg', 'url': ''}],
        '2026-12-10',
        {},
    )
    assert rows == [] and skipped == 1
    print('self-check ok')
