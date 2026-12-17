/**
 * Accessibility check: opens every screen in Chrome, in light and dark, and runs the
 * axe rules for WCAG 2.2 A and AA. Exits 1 on any violation.
 *
 *   pnpm --filter @faxfhir/web build && pnpm --filter @faxfhir/web a11y
 *
 * The API is a stub that answers with `fixtures.json`: real answers of our API for
 * synthetic referrals. The session cookie is sealed with a secret made up for this run.
 * axe finds only part of all problems; a screen reader pass by a person is still needed.
 */
/* eslint-disable no-console -- a command line script: printing is its output */
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { fileURLToPath } from 'node:url';
import { AxeBuilder } from '@axe-core/playwright';
import { chromium } from 'playwright-core';
import { seal } from '../src/lib/auth/seal.ts';

const WEB_PORT = 3199;
const API_PORT = 8199;
const BASE = `http://localhost:${WEB_PORT}`;
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const root = fileURLToPath(new URL('..', import.meta.url));
const { documents, routes } = JSON.parse(
  readFileSync(new URL('./fixtures.json', import.meta.url), 'utf8'),
);
// One white pixel: page images are pictures of faxes, which axe cannot judge anyway.
const PIXEL = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGP4DwABAQEAsyqfygAAAABJRU5ErkJggg==',
  'base64',
);

const api = createServer((request, response) => {
  const url = request.url ?? '';
  if (url.endsWith('/image')) {
    response.writeHead(200, { 'content-type': 'image/png' }).end(PIXEL);
    return;
  }
  const body = routes[url] ?? routes[url.split('?')[0]];
  response.writeHead(body ? 200 : 404, { 'content-type': 'application/json' });
  response.end(JSON.stringify(body ?? { detail: { reason: 'not_found' } }));
});

const secret = randomBytes(32).toString('hex');
const web = spawn(
  process.execPath,
  ['node_modules/next/dist/bin/next', 'start', '--port', `${WEB_PORT}`],
  {
    cwd: root,
    stdio: ['ignore', 'ignore', 'inherit'],
    env: {
      ...process.env,
      FAXFHIR_AUTH_CLIENT_IDS: 'a11y',
      FAXFHIR_WEB_SESSION_SECRET: secret,
      FAXFHIR_WEB_BASE_URL: `${BASE}/`,
      FAXFHIR_API_URL: `http://localhost:${API_PORT}/`,
    },
  },
);

async function ready() {
  for (let i = 0; i < 60; i += 1) {
    try {
      if ((await fetch(`${BASE}/signin`)).ok) return;
    } catch {
      // not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error('the web app did not start');
}

let problems = 0;
let checks = 0;

async function check(page, name) {
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
    // Fades and slides would be measured half way through.
    await page.evaluate(() =>
      Promise.all(document.getAnimations().map((a) => a.finished.catch(() => null))),
    );
    await analyze(page, `${name} (${theme})`);
  }
}

async function analyze(page, name) {
  const { violations } = await new AxeBuilder({ page })
    .options({ runOnly: TAGS, resultTypes: ['violations'] })
    .analyze();
  checks += 1;
  problems += violations.length;
  const seconds = (performance.now() / 1000).toFixed(0);
  console.log(`${violations.length ? 'FAIL' : 'ok  '} ${seconds}s ${name}`);
  for (const v of violations) {
    console.log(`     ${v.id} (${v.impact}): ${v.help}`);
    for (const node of v.nodes.slice(0, 4)) {
      console.log(`       ${node.target.join(' ')}`);
      console.log(`       ${node.failureSummary?.split('\n').slice(1, 3).join(' ').trim()}`);
    }
  }
}

async function open(page, path, heading = 'h1') {
  const response = await page.goto(BASE + path, { waitUntil: 'networkidle' });
  if (!response?.ok() || new URL(page.url()).pathname !== path.split('?')[0]) {
    throw new Error(`${path} answered ${response?.status()} at ${page.url()}`);
  }
  await page.locator(heading).first().waitFor();
}

async function checkDocument(page, name, id) {
  await open(page, `/documents/${id}`);
  const tabs = page.getByRole('tab');
  const count = await tabs.count();
  if (count === 0) await check(page, `document ${name}`);
  for (let i = 0; i < count; i += 1) {
    const label = (await tabs.nth(i).innerText()).replace(/\s+/g, ' ').trim();
    await tabs.nth(i).click();
    await page.waitForLoadState('networkidle');
    await check(page, `document ${name}, tab ${label}`);
  }
}

async function checkDialogs(page, id) {
  await open(page, `/documents/${id}`);
  for (const label of [/^approve/i, /^reject/i]) {
    const button = page.getByRole('button', { name: label }).first();
    if (!(await button.count()) || !(await button.isEnabled())) {
      throw new Error(`no usable button ${label}`);
    }
    await button.click();
    await page.getByRole('dialog').waitFor();
    await check(page, `dialog ${label}`);
    await page.keyboard.press('Escape');
    await page.getByRole('dialog').waitFor({ state: 'detached' });
  }
  for (const label of ['More actions', 'Account menu']) {
    await page.getByRole('button', { name: label }).click();
    await page.getByRole('menu').waitFor();
    await check(page, `menu ${label}`);
    await page.keyboard.press('Escape');
    await page.getByRole('menu').waitFor({ state: 'detached' });
  }
}

let browser;
try {
  await new Promise((resolve) => api.listen(API_PORT, resolve));
  await ready();
  browser = await chromium.launch({ channel: 'chrome' });
  const now = Date.now();
  const session = {
    accessToken: 'a11y',
    refreshToken: null,
    expiresAt: now + 3_600_000,
    practitioner: routes['/v1/me'].practitioner,
    displayName: 'Synthetic Supervisor',
    startedAt: now,
  };
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await open(page, '/signin');
  await check(page, 'sign in');
  await context.addCookies([
    { name: 'faxfhir_session', value: seal(session, secret, 'session'), url: BASE },
  ]);
  for (const path of ['/queue', '/dashboard', '/operations']) {
    await open(page, path);
    await check(page, path);
  }
  // Two tabs share the documents: one is slow, more need a lot of memory.
  const queue = Object.entries(documents);
  const drain = async (tab) => {
    for (let next = queue.shift(); next; next = queue.shift()) await checkDocument(tab, ...next);
  };
  await Promise.all([drain(page), context.newPage().then(drain)]);
  await checkDialogs(page, documents.review);
  console.log(`${checks} checks, ${problems} problems`);
} catch (error) {
  problems += 1;
  console.error(error);
} finally {
  await browser?.close();
  web.kill();
  api.close();
}
process.exit(problems || !checks ? 1 : 0);
