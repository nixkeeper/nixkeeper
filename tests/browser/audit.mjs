// The browser audit: opens each view of views.txt in headless Chromium, at a
// phone's size and a desktop's, keeps a screenshot of each, and fails on
// what a person would see go wrong:
//   - an uncaught exception, or an error in the console;
//   - a request to the page's own site that fails (a missing data file);
//   - the page still loading after LOAD_SECONDS, or showing its error box;
//   - on the phone, the page wider than the screen;
//   - a link on the page's own site that doesn't answer (each checked once,
//     at most LINKS_CHECKED of them);
//   - a request to another site, or a redirect of one to another site, but
//     for maintainers' avatars (expectedOffSite; the page's fonts came from
//     Google Fonts until December 2026: every visit told Google). A link
//     that redirects to another site is fine: it's followed only when
//     clicked.
// Requests to other sites are refused, so the result doesn't depend on the
// network (the build sandbox has none); the summary names their hosts.
//
// Run by nixkeeper-browser-audit (nix/browser-audit.nix), which serves the
// page and its data (or names a live site), with Playwright and its Chromium
// from nixpkgs:
//   node audit.mjs --url <base> --views <file> --out <folder>

import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';

const { chromium } = createRequire(import.meta.url)('playwright-core');

const VIEWPORTS = [
  { name: 'phone', width: 390, height: 844, isMobile: true, hasTouch: true },
  { name: 'desktop', width: 1280, height: 900, isMobile: false, hasTouch: false },
];
const LOAD_SECONDS = 20;
const LINKS_CHECKED = 300;
const REDIRECTS_FOLLOWED = 5;
// The one thing the page asks another site for on purpose: maintainers'
// avatars (github.com/<handle>.png, in a package's panel), as images.
function expectedOffSite(request) {
  const url = new URL(request.url());
  return (
    url.host === 'github.com' &&
    /^\/[^/]+\.png$/.test(url.pathname) &&
    request.resourceType() === 'image'
  );
}

function args(argv) {
  const out = { views: null, url: null, out: 'browser-audit' };
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i].replace(/^--/, '');
    if (!(key in out) || argv[i + 1] === undefined)
      throw new Error(`unknown or empty option: ${argv[i]}`);
    out[key] = argv[i + 1];
  }
  if (!out.url || !out.views)
    throw new Error('usage: audit.mjs --url <base> --views <file> [--out <folder>]');
  return out;
}

// views.txt: "name address" per line, # for comments.
function readViews(file) {
  return fs
    .readFileSync(file, 'utf8')
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'))
    .map((line) => {
      const [name, address] = line.split(/\s+/);
      return { name, address };
    });
}

// One view at one size: its problems, and the links it has to its own site.
async function audit(browser, base, view, viewport, out) {
  const problems = [];
  const unexpected = new Set();
  const origin = new URL(base).origin;
  const context = await browser.newContext({
    viewport: { width: viewport.width, height: viewport.height },
    isMobile: viewport.isMobile,
    hasTouch: viewport.hasTouch,
    // A service worker's requests would pass by the route below.
    serviceWorkers: 'block',
  });
  // Off-site requests (GitHub avatars and the like) are refused, here and
  // in the build sandbox alike, which has no network: the audit checks the
  // site, not the places it links to. Their hosts are listed in the summary.
  const offSite = (url) => !url.startsWith('data:') && new URL(url).origin !== origin;
  await context.route('**/*', (route) => {
    const url = route.request().url();
    if (!offSite(url)) return route.continue();
    const host = new URL(url).host;
    blockedHosts.add(host);
    if (!expectedOffSite(route.request())) unexpected.add(host);
    return route.abort('blockedbyclient');
  });
  // WebSockets pass by the route too, and have their own (ws: and wss:
  // addresses, so by host): refused the same way, never connected, and
  // never expected.
  const ownHost = new URL(origin).host;
  await context.routeWebSocket(
    (url) => url.host !== ownHost,
    (ws) => {
      const host = new URL(ws.url()).host;
      blockedHosts.add(host);
      unexpected.add(host);
      ws.close();
    },
  );
  const page = await context.newPage();
  // The route sees a request's first address only: where a redirect takes
  // it off the site, the browser goes. That's a problem, and the summary
  // says where.
  page.on('request', (r) => {
    if (!r.redirectedFrom() || !offSite(r.url())) return;
    const host = new URL(r.url()).host;
    redirectedHosts.add(host);
    unexpected.add(host);
  });
  page.on('pageerror', (e) => problems.push(`exception: ${e.message}`));
  page.on('console', (m) => {
    const where = m.location()?.url;
    if (m.type() !== 'error') return;
    // The console's own line for a refused off-site request.
    if (where && offSite(where) && m.text().startsWith('Failed to load resource')) return;
    problems.push(`console error: ${m.text()}`);
  });
  // A request that got its answer isn't a failure, whatever follows:
  // Chromium reports the page's HEAD probe of index.json (page/data.js) as
  // aborted after its 200, having no body to read.
  const answered = new WeakSet();
  page.on('response', (r) => {
    answered.add(r.request());
    if (new URL(r.url()).origin === origin && r.status() >= 400)
      problems.push(`${r.status()}: ${r.url()}`);
  });
  page.on('requestfailed', (r) => {
    if (new URL(r.url()).origin === origin && !answered.has(r))
      problems.push(`request failed: ${r.url()} (${r.failure()?.errorText})`);
  });
  await page.goto(new URL(view.address, base).href, { waitUntil: 'load' });
  try {
    // Loaded: the loading line gone and the footer shown (doneLoading in app.js).
    await page.waitForFunction(
      () =>
        !document.getElementById('loading') && document.getElementById('about')?.hidden === false,
      null,
      { timeout: LOAD_SECONDS * 1000 },
    );
    await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
  } catch {
    problems.push(`still loading after ${LOAD_SECONDS} s`);
  }
  const errors = await page.locator('#content .error').allInnerTexts();
  for (const text of errors) problems.push(`error shown: ${text.replace(/\s+/g, ' ').trim()}`);
  if (viewport.isMobile) {
    const [wide, screen] = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      window.innerWidth,
    ]);
    if (wide > screen + 1) problems.push(`wider than the screen: ${wide}px for ${screen}px`);
  }
  const links = await page.evaluate(
    (own) =>
      [...document.querySelectorAll('a[href]')]
        .map((a) => new URL(a.getAttribute('href'), location.href))
        .filter((u) => u.origin === own)
        .map((u) => u.origin + u.pathname),
    origin,
  );
  await page.screenshot({ path: path.join(out, `${view.name}-${viewport.name}.png`) });
  await context.close();
  for (const host of [...unexpected].sort()) problems.push(`asked another site: ${host}`);
  return { problems, links };
}

const options = args(process.argv.slice(2));
fs.mkdirSync(options.out, { recursive: true });
// Nothing left from an earlier run to be taken for this one's: its report
// and the screenshots it names the same way, nothing else in the folder.
const views = readViews(options.views);
const ours = new Set(['problems.txt']);
for (const view of views)
  for (const viewport of VIEWPORTS) ours.add(`${view.name}-${viewport.name}.png`);
for (const file of ours) fs.rmSync(path.join(options.out, file), { force: true });
const browser = await chromium.launch({ channel: 'chromium' });
const found = [];
const blockedHosts = new Set();
const redirectedHosts = new Set();
const site = new URL(options.url).origin;
const links = new Set();
try {
  for (const view of views) {
    for (const viewport of VIEWPORTS) {
      const result = await audit(browser, options.url, view, viewport, options.out);
      for (const problem of result.problems)
        found.push(`${view.name} (${viewport.name}): ${problem}`);
      for (const link of result.links) if (new URL(link).origin === site) links.add(link);
      console.log(`${result.problems.length ? '✗' : '✓'} ${view.name} (${viewport.name})`);
    }
  }
} finally {
  await browser.close();
}
// The links, each once: only whether the site answers (the page's own views
// all answer with index.html; what they show is the views' job above).
// Redirects are followed by hand, on the site only: one to another site
// counts as an answer, and its host is listed with the refused ones.
async function answer(link) {
  let url = link;
  for (let hops = 0; hops <= REDIRECTS_FOLLOWED; hops++) {
    const res = await fetch(url, { method: 'HEAD', redirect: 'manual' }).catch((e) => ({
      status: e.message,
    }));
    const next = res.headers?.get('location');
    if (!(res.status >= 300 && res.status < 400 && next)) return res.status;
    if (!URL.canParse(next, url)) return `${res.status} to a bad address (${next})`;
    url = new URL(next, url).href;
    if (new URL(url).origin !== site) {
      blockedHosts.add(new URL(url).host);
      return res.status;
    }
  }
  return `more than ${REDIRECTS_FOLLOWED} redirects`;
}
for (const link of [...links].slice(0, LINKS_CHECKED)) {
  const status = await answer(link);
  if (!(status < 400)) found.push(`link: ${link} answered ${status}`);
}
const summary = found.length
  ? `${found.length} problem${found.length > 1 ? 's' : ''}:\n${found.map((p) => `  ${p}`).join('\n')}`
  : 'No problems.';
const hosts = (what, set) => (set.size ? `\n${what}: ${[...set].sort().join(', ')}.` : '');
const blocked =
  hosts('Off-site requests refused', blockedHosts) +
  hosts('Off-site addresses reached by a redirect', redirectedHosts);
fs.writeFileSync(path.join(options.out, 'problems.txt'), `${summary}${blocked}\n`);
console.log(`${summary}${blocked}`);
process.exit(found.length ? 1 : 0);
