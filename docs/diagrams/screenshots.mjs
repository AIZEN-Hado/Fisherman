// Regenerates the dashboard screenshots used in the README.
//
//   node docs/diagrams/screenshots.mjs <toy-url> <retail-url>
//
// <toy-url> serves the README quickstart database (plus a `calibrate` run) and
// <retail-url> serves benchmarks.retail output. CONTRIBUTING.md has the commands.
import { createRequire } from 'node:module';
import path from 'node:path';

// require, not import, so a globally installed Playwright (NODE_PATH) works too.
const { chromium } = createRequire(import.meta.url)('playwright');

const [toy, retail] = process.argv.slice(2);
if (!toy || !retail) {
  console.error('usage: node docs/diagrams/screenshots.mjs <toy-url> <retail-url>');
  process.exit(1);
}
const docs = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');
const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1280, height: 540 }, deviceScaleFactor: 2, colorScheme: 'light', reducedMotion: 'reduce',
});
const page = await context.newPage();
// The background grain is barely visible and doubles the size of every PNG.
await page.addInitScript(() => addEventListener('DOMContentLoaded', () => {
  const plain = new CSSStyleSheet();
  plain.replaceSync('body::before { display: none !important; }');
  document.adoptedStyleSheets = [plain];
}));
const pair = 'a=baseline&b=candidate';
for (const [name, route] of [['dashboard', '/'], ['compare', `/compare?${pair}`], ['diff', `/diff?${pair}`], ['calibration', '/calibration']]) {
  await page.goto(toy + route);
  await page.screenshot({ path: path.join(docs, 'assets', `dash-${name}.png`) });
}
// The missing refund: the tool says "issued" while the ledger stays empty.
await page.goto(`${retail}/runs/tool-regression`);
const trace = page.locator('tr', { hasText: 'refund_before_deadline' }).locator('a[href^="/trace/"]').first();
await page.goto(retail + await trace.getAttribute('href'));
await page.screenshot({ path: path.join(docs, 'retail-trace.png'), fullPage: true });
await browser.close();
