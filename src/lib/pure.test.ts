import assert from 'node:assert/strict';
import test from 'node:test';
import {
  answerChat,
  buildCsp,
  ebayItemPath,
  escapeHtml,
  etsyItemPath,
  hexColor,
  listingSlug,
  looksSensitive,
  normalizeSettings,
  paypalLines,
  publicHttpsUrl,
  renderRichText,
  shiftSeconds,
  stripeLink,
} from './pure.ts';

test('e-waste stays on the waitlist until launch mode is live', () => {
  const blank = normalizeSettings({});
  assert.equal(blank.ewaste_launch_mode, 'waitlist');
  assert.equal(blank.ewaste_partner_name, '');
  assert.equal(blank.ewaste_phone, '');
  assert.equal(blank.ewaste_response_time, '');
  assert.equal(blank.ewaste_year, '');
  const live = normalizeSettings({
    ewaste_launch_mode: 'live',
    ewaste_partner_name: 'Example Destruction',
    ewaste_phone: '650-555-0100',
    ewaste_response_time: '1–2 business days',
    ewaste_year: '2026',
  });
  assert.equal(live.ewaste_launch_mode, 'live');
  assert.equal(live.ewaste_partner_name, 'Example Destruction');
  assert.equal(live.ewaste_year, '2026');
  assert.equal(normalizeSettings({ ewaste_launch_mode: 'certified' }).ewaste_launch_mode, 'waitlist');
});

test('listing slugs match the Python page generator', () => {
  assert.equal(listingSlug('AT&T Edgewater EdgeMarc'), 'at-and-t-edgewater-edgemarc');
  assert.equal(
    listingSlug('HP 49A Q5949A Black LaserJet Toner Cartridge NEW SEALED'),
    'hp-49a-q5949a-black-laserjet-toner-cartridge-new',
  );
  assert.equal(
    listingSlug('ICS Electronics 488-PCI GPIB IEEE-488 PCI Interface Controller Card Tested'),
    'ics-electronics-488-pci-gpib-ieee-488-pci-interf',
  );
  assert.equal(listingSlug('***'), 'item');
  assert.equal(ebayItemPath('206723311901', 'AT&T Edgewater EdgeMarc'), '/items/206723311901-at-and-t-edgewater-edgemarc.html');
  assert.equal(etsyItemPath('4607240761', 'AT&T Edgewater EdgeMarc'), '/etsy/4607240761-at-and-t-edgewater-edgemarc.html');
});

test('shift settings stay in range', () => {
  assert.equal(shiftSeconds(8), 12);
  assert.equal(shiftSeconds(24), 20);
  assert.equal(shiftSeconds('16'), 16);
  assert.equal(hexColor('#1c3f73', '#000000'), '#1c3f73');
  assert.equal(hexColor('red', '#e0b45a'), '#e0b45a');
});

test('escapes markup', () => {
  assert.equal(escapeHtml('<script>"x"'), '&lt;script&gt;&quot;x&quot;');
});

test('markdown does not keep raw html', () => {
  const html = renderRichText('Hello <script>alert(1)</script>\n\n[[product:missing]]', { products: [], amazonTag: '' });
  assert.equal(html.includes('<script>'), false);
  assert.match(html, /not on the site/);
});

test('affiliate card has no price field', () => {
  const html = renderRichText('[[affiliate:amazon|Sleeve|https://www.amazon.com/dp/REPLACE|Placeholder]]', {
    products: [],
    amazonTag: '',
  });
  assert.match(html, /sponsored nofollow noopener noreferrer/);
  assert.equal(/\$\d/.test(html), false);
});

test('promo cents add up', () => {
  const quote = paypalLines(
    [
      { name: 'A', unitPrice: 10, qty: 2, sku: 'a' },
      { name: 'B', unitPrice: 5, qty: 1, sku: 'b' },
    ],
    'WELCOME10',
    [{ code: 'WELCOME10', label: '10%', percent: 10, active: true }],
  );
  const cents = quote.lines.reduce((sum, line) => sum + Math.round(Number(line.amount) * 100) * line.quantity, 0);
  assert.equal(cents, Math.round(quote.total * 100));
  assert.equal(quote.applied, 'WELCOME10');
});

test('csp allows paypal and a configured form host only', () => {
  const csp = buildCsp({ formOrigins: ['https://formspree.io'], connectOrigins: [], imgHosts: [] });
  assert.match(csp, /https:\/\/www\.paypal\.com/);
  assert.match(csp, /https:\/\/formspree\.io/);
  assert.equal(csp.includes('unsafe-inline'), false);
});

test('chat refuses card-like text and answers shipping', () => {
  const sensitive = answerChat('my card is 4242 4242 4242 4242', [], []);
  assert.match(sensitive.text, /do not send card numbers/i);
  const shipping = answerChat('how does shipping work?', [
    { id: 'shipping', question: 'How does shipping work?', keywords: ['ship', 'shipping'], answer: 'We ship from Palo Alto.' },
  ], []);
  assert.match(shipping.text, /Palo Alto/);
});

test('rejects localhost chat endpoints and loose stripe hosts', () => {
  assert.equal(publicHttpsUrl('http://127.0.0.1:11434'), '');
  assert.equal(publicHttpsUrl('https://localhost/chat'), '');
  assert.equal(stripeLink('https://example.com/pay'), '');
  assert.match(stripeLink('https://buy.stripe.com/test_123'), /buy\.stripe\.com/);
});

test('sensitive password phrase', () => {
  assert.equal(looksSensitive('my password is hunter2'), true);
});
