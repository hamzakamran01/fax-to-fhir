/**
 * Scripted demo walkthrough (PLAN 6.6).
 *
 * Drives the running review app through the demo path and saves numbered
 * screenshots plus a silent video with on-screen captions:
 *
 *   queue -> review with evidence -> correct a field -> approve and write ->
 *   write tracked -> operations (supervisor)
 *
 * Synthetic data only. Usage (stack running, demo staff created):
 *
 *   FAXFHIR_DEMO_PASSWORD=... pnpm --filter @faxfhir/demo walkthrough [document-id]
 *
 * Without a document id it opens the first document in the queue.
 *
 * Environment:
 *   FAXFHIR_DEMO_BASE_URL    review app (default http://localhost:3100)
 *   FAXFHIR_DEMO_PASSWORD    password of the demo staff (required)
 *   FAXFHIR_DEMO_COORDINATOR coordinator email (default demo.coordinator@example.com)
 *   FAXFHIR_DEMO_SUPERVISOR  supervisor email (default demo.supervisor@example.com)
 *   FAXFHIR_DEMO_OUT         output folder (default ./demo-output, gitignored)
 *   FAXFHIR_DEMO_FIX         corrections, "Label=value;Label=value" (default "Sex=Female").
 *                            Use values that are on the fax: the script writes them.
 */

import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { chromium } from 'playwright';

const BASE = (process.env.FAXFHIR_DEMO_BASE_URL ?? 'http://localhost:3100').replace(/\/$/, '');
const PASSWORD = process.env.FAXFHIR_DEMO_PASSWORD;
const COORDINATOR = process.env.FAXFHIR_DEMO_COORDINATOR ?? 'demo.coordinator@example.com';
const SUPERVISOR = process.env.FAXFHIR_DEMO_SUPERVISOR ?? 'demo.supervisor@example.com';
const OUT = resolve(process.env.FAXFHIR_DEMO_OUT ?? 'demo-output');
const FIXES = (process.env.FAXFHIR_DEMO_FIX ?? 'Sex=Female')
  .split(';')
  .map((pair) => pair.split('=').map((part) => part.trim()))
  .filter(([label, value]) => label && value);
const VIEWPORT = { width: 1440, height: 900 };
const PAUSE = Number(process.env.FAXFHIR_DEMO_PAUSE_MS ?? 1800);

if (!PASSWORD) {
  console.error('FAXFHIR_DEMO_PASSWORD is not set (the demo staff password).');
  process.exit(2);
}
mkdirSync(OUT, { recursive: true });

let shot = 0;
async function capture(page, name) {
  shot += 1;
  const file = `${OUT}/${String(shot).padStart(2, '0')}-${name}.png`;
  await page.screenshot({ path: file });
  console.log(`saved ${file}`);
}

/** A caption bar for the silent video. It is removed before each screenshot. */
async function caption(page, text) {
  await page.evaluate((t) => {
    let bar = document.getElementById('demo-caption');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'demo-caption';
      Object.assign(bar.style, {
        position: 'fixed',
        left: '50%',
        bottom: '28px',
        transform: 'translateX(-50%)',
        zIndex: '2147483647',
        maxWidth: '880px',
        padding: '12px 20px',
        borderRadius: '12px',
        background: 'rgba(15, 23, 42, 0.92)',
        color: 'white',
        font: '500 17px/1.4 system-ui, sans-serif',
        boxShadow: '0 8px 30px rgba(0,0,0,0.25)',
        pointerEvents: 'none',
      });
      document.body.appendChild(bar);
    }
    bar.textContent = t;
    bar.style.display = 'block';
  }, text);
  await page.waitForTimeout(PAUSE);
}

async function hideCaption(page) {
  await page.evaluate(() => {
    const bar = document.getElementById('demo-caption');
    if (bar) bar.style.display = 'none';
  });
}

async function step(page, text, name) {
  await caption(page, text);
  await hideCaption(page);
  await capture(page, name);
  await caption(page, text);
}

/** Sign in through Medplum (email, password, then its scope page if shown). */
async function signIn(page, email) {
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'commit' });
  await page.waitForSelector('input[name="email"]', { timeout: 30_000 });
  await page.fill('input[name="email"]', email);
  await page.click('button[type="submit"]');
  const password = page.locator('input[name="password"]');
  await password.waitFor({ timeout: 15_000 });
  await password.fill(PASSWORD);
  await page.click('button[type="submit"]');
  for (let i = 0; i < 20 && !page.url().startsWith(BASE); i += 1) {
    const scope = page.getByRole('button', { name: 'Set Scope' });
    if (await scope.count())
      await scope
        .first()
        .click()
        .catch(() => {});
    await page.waitForTimeout(500);
  }
  await page.waitForURL((url) => url.href.startsWith(BASE), { waitUntil: 'commit' });
}

const browser = await chromium.launch();
try {
  // ---------------------------------------------------------------- coordinator
  const coordinator = await browser.newContext({
    viewport: VIEWPORT,
    recordVideo: { dir: OUT, size: VIEWPORT },
  });
  const page = await coordinator.newPage();
  await signIn(page, COORDINATOR);

  await page.goto(`${BASE}/queue`);
  await page.waitForLoadState('networkidle');
  await step(
    page,
    'Faxed referrals land in one queue, sorted by priority and SLA. Nothing reaches the EHR without a person.',
    'queue',
  );

  const documentId = process.argv[2];
  if (documentId) await page.goto(`${BASE}/documents/${documentId}`);
  else
    await page
      .getByRole('link', { name: /review/i })
      .first()
      .click();
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(800);
  await step(
    page,
    'The draft: every field was read from the fax, and the banner says why this one needs a person.',
    'review',
  );

  const dob = page.getByRole('button', { name: /Date of birth/ }).first();
  if (await dob.count()) {
    await dob.click();
    await page.waitForTimeout(600);
    await step(page, 'Click a field to see exactly where on the page it came from.', 'evidence');
  }

  for (const [label, value] of FIXES) {
    const edit = page.getByRole('button', { name: `Edit ${label}` }).first();
    if (!(await edit.count())) continue;
    await edit.click();
    const input = page.getByLabel(`New value for ${label}`);
    if ((await input.evaluate((el) => el.tagName)) === 'SELECT') {
      await input.selectOption({ label: value });
    } else {
      await input.fill(value);
    }
    await caption(page, `The OCR missed "${label}". The coordinator types it from the page.`);
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    await page.waitForTimeout(900);
  }
  if (FIXES.length) {
    await step(
      page,
      'Corrections are saved and audited; what the machine read stays visible.',
      'corrected',
    );
  }

  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await page.getByRole('dialog').waitFor();
  await step(
    page,
    'One approval writes one FHIR transaction, with Provenance naming the approver.',
    'approve',
  );
  await page.getByRole('button', { name: 'Approve and write' }).click();
  await page
    .getByText(/written to the EHR|Written/i)
    .first()
    .waitFor({ timeout: 60_000 })
    .catch(() => console.warn('the write did not report written within 60 s'));
  await page.waitForTimeout(800);
  await step(page, 'Written, exactly once: a retry reuses the same idempotency key.', 'written');
  await coordinator.close();

  // ---------------------------------------------------------------- supervisor
  const supervisor = await browser.newContext({
    viewport: VIEWPORT,
    recordVideo: { dir: OUT, size: VIEWPORT },
  });
  const sup = await supervisor.newPage();
  await signIn(sup, SUPERVISOR);
  await sup.goto(`${BASE}/operations`);
  await sup.waitForLoadState('networkidle');
  await step(
    sup,
    'Supervisors run the kill switch, retry failed writes and replay documents stuck in the pipeline.',
    'operations',
  );
  await sup.goto(`${BASE}/dashboard`);
  await sup.waitForLoadState('networkidle');
  await sup.waitForTimeout(800);
  await step(sup, 'Latency, cost per referral and throughput, from the stage runs.', 'dashboard');
  await supervisor.close();
} finally {
  await browser.close();
}
console.log(`done: screenshots and .webm videos in ${OUT}`);
