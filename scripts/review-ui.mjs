// Local browser QA using the central Taste skill's zero-dependency CDP client.
// Run against `vite preview` (HG_REVIEW_URL, default :4173) with a migrated API.
// Monitoring checks are read-only; manual evaluation does not send notifications.
import { Browser } from '../../Skills/taste-skill/skills/taste-skill/scripts/lib/cdp.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const out = '.taste-skill/review';
mkdirSync(out, { recursive: true });
const browser = await Browser.launch();
const reviewUrl = process.env.HG_REVIEW_URL ?? 'http://127.0.0.1:4173';
const report = { checks: [], errors: [], screenshots: [] };
const check = (condition, name) => { assert.ok(condition, name); report.checks.push(name); };
const click = (page, label) => page.eval(text => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === text);
  if (!button) throw new Error(`No button: ${text}`);
  button.click();
}, label);
const settle = page => page.eval(() => new Promise(r => setTimeout(r, 450)));
const snap = async (page, name) => {
  const path = `${out}/${name}.jpg`;
  await page.screenshot({ path, fullPage: true });
  report.screenshots.push(path);
};
try {
  const page = await browser.newPage({ width: 1440, height: 1000 });
  await page.goto(reviewUrl);
  if (process.env.HG_REVIEW_API_KEY) {
    await page.eval(key => localStorage.setItem('hg_api_key', key), process.env.HG_REVIEW_API_KEY);
    await page.goto(reviewUrl);
  }
  await page.eval(() => document.fonts.ready);
  check(await page.eval(() => document.fonts.check('14px "Public Sans"')), 'Local Public Sans font loaded');
  await snap(page, 'desktop-empty');
  await click(page, 'Analyze config');
  await page.eval(() => new Promise((resolve, reject) => {
    const start = Date.now();
    const timer = setInterval(() => {
      if (document.querySelectorAll('.react-flow__node').length) { clearInterval(timer); resolve(true); }
      else if (Date.now() - start > 12000) { clearInterval(timer); reject(new Error('Topology did not load')); }
    }, 100);
  }));
  check(await page.eval(() => document.querySelectorAll('.react-flow__node').length === 6), 'Sample parses to six real topology nodes');
  await snap(page, 'desktop-topology');

  const labels = ['Overview', 'Findings', 'Alerts & channels', 'Configuration', 'Cluster', 'Certificates & TLS', 'Versions', 'Security', 'Assistant', 'Audit log'];
  for (const label of labels) {
    await page.eval(text => [...document.querySelectorAll('.app-sidebar nav button')].find(b => b.textContent.includes(text)).click(), label);
    await settle(page);
    check(await page.eval(() => document.querySelectorAll('h1').length === 1), `${label}: one screen heading`);
    check(await page.eval(() => document.documentElement.scrollWidth <= innerWidth), `${label}: no page overflow`);
    await snap(page, 'desktop-' + label.toLowerCase().replace(/[^a-z]+/g, '-'));
  }
  await page.eval(() => [...document.querySelectorAll('.app-sidebar nav button')].find(b => b.textContent.includes('Alerts & channels')).click());
  await settle(page);
  await page.eval(() => new Promise((resolve, reject) => {
    const start = Date.now();
    const timer = setInterval(() => {
      const meta = document.querySelector('.monitoring-meta')?.textContent ?? '';
      if (meta.includes('Last refreshed')) { clearInterval(timer); resolve(true); }
      else if (Date.now() - start > 10000) { clearInterval(timer); reject(new Error('Monitoring resources did not load: ' + document.querySelector('.monitoring-inline-error')?.textContent)); }
    }, 100);
  }));
  check(await page.eval(() => !!document.querySelector('#incidents-heading')), 'Monitoring opens on real incident timeline');
  check(await page.eval(() => !document.querySelector('.config-editor') && document.querySelector('.context-label')?.textContent === 'Monitoring workspace'), 'Monitoring defaults to a full-width workspace without sample-config scope');
  check(await page.eval(() => !document.querySelector('.monitoring-inline-error')), 'Monitoring API reads succeed');
  await snap(page, 'desktop-monitoring-incidents');
  for (const view of ['Channels', 'Automation', 'Maintenance', 'Delivery history']) {
    await click(page, view);
    await settle(page);
    check(await page.eval(() => document.documentElement.scrollWidth <= innerWidth), `${view}: monitoring view has no page overflow`);
    await snap(page, 'desktop-monitoring-' + view.toLowerCase().replace(/[^a-z]+/g, '-'));
  }
  await click(page, 'Channels');
  await settle(page);
  check(await page.eval(() => !!document.querySelector('.channel-form input[type="email"][multiple]')), 'SMTP channel form accepts explicitly labelled multiple recipients');
  await click(page, 'Automation');
  await settle(page);
  check(await page.eval(async () => {
    const key = localStorage.getItem('hg_api_key');
    const settings = await fetch('/api/monitoring/settings', { headers: key ? { 'X-API-Key': key } : {} }).then(r => r.json());
    return document.querySelector('.monitoring-switch input').checked === settings.enabled
      && document.querySelector('#monitoring-thresholds').value === settings.cert_expiry_days.join(', ');
  }), 'Automation controls reflect saved API settings without enabling the scheduler');
  check(await page.eval(() => [...document.querySelectorAll('button')].find(b => b.textContent === 'Save automation settings')?.disabled), 'Unchanged automation settings cannot submit');
  await click(page, 'Maintenance');
  await settle(page);
  check(await page.eval(() => document.querySelectorAll('.monitoring-settings input[type="datetime-local"]').length === 2), 'Maintenance has labelled local start/end time controls');
  await click(page, 'Manual evaluation');
  await settle(page);
  await page.eval(() => {
    window.__alertBody = null;
    const original = window.fetch.bind(window);
    window.fetch = (url, opts) => {
      if (String(url).includes('/alerts/evaluate')) window.__alertBody = JSON.parse(opts.body);
      return original(url, opts);
    };
    document.querySelector('.scan-toggle input').click();
  });
  await click(page, 'Evaluate alerts');
  await settle(page);
  check(await page.eval(() => window.__alertBody?.read_certs === true && window.__alertBody?.thresholds.cert_expiry_days === 30), 'Certificate scan options reach the real API');
  check(await page.eval(() => !!document.querySelector('.evaluated-alerts')), 'Alert evaluation renders results');

  await click(page, 'Incidents');
  await settle(page);
  await page.setViewport({ width: 768, height: 1024 });
  await snap(page, 'tablet-monitoring-incidents');
  check(await page.eval(() => document.documentElement.scrollWidth <= innerWidth), 'Tablet has no page overflow');
  await page.setViewport({ width: 390, height: 844, mobile: true });
  await settle(page);
  const hideConfigVisible = await page.eval(() => [...document.querySelectorAll('button')].some(button => button.textContent.trim() === 'Hide config'));
  if (hideConfigVisible) await click(page, 'Hide config');
  check(await page.eval(() => !document.querySelector('.config-editor')), 'Mobile monitoring keeps the editor closed');
  await click(page, 'Show config');
  const workingCopy = await page.eval(() => document.querySelector('.config-editor textarea').value);
  await click(page, 'Hide config');
  await click(page, 'Show config');
  check(await page.eval(value => document.querySelector('.config-editor textarea').value === value, workingCopy), 'Show/hide configuration preserves the working copy');
  await click(page, 'Hide config');
  await snap(page, 'mobile-monitoring-incidents');
  check(await page.eval(() => document.documentElement.scrollWidth <= innerWidth), 'Mobile alerts have no page overflow');
  await click(page, 'Automation');
  await settle(page);
  await snap(page, 'mobile-monitoring-automation');
  check(await page.eval(() => document.documentElement.scrollWidth <= innerWidth), 'Mobile automation settings fit the viewport');
  await click(page, 'Incidents');
  await page.eval(() => document.querySelector('[aria-label="Open navigation"]').click());
  await settle(page);
  check(await page.eval(() => document.querySelector('.app-sidebar').classList.contains('is-open') && document.querySelector('.app-content').inert), 'Mobile menu opens and background is inert');
  await snap(page, 'mobile-navigation');
  await page.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape' });
  await page.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape' });
  await settle(page);
  check(await page.eval(() => !document.querySelector('.app-sidebar').classList.contains('is-open')), 'Escape dismisses mobile navigation');
  check(await page.eval(() => document.activeElement?.getAttribute('aria-label') === 'Open navigation'), 'Focus returns to the navigation trigger');
  await page.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab' });
  await page.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab' });
  check(await page.eval(() => document.activeElement?.matches('button,a,input,textarea,select,summary')), 'Keyboard Tab reaches an interactive control');
  await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
  check(await page.eval(() => matchMedia('(prefers-reduced-motion: reduce)').matches && getComputedStyle(document.querySelector('button')).transitionDuration === '0s'), 'Reduced motion removes control transitions');
  report.errors.push(...page.consoleErrors);
  check(report.errors.length === 0, 'No uncaught JavaScript errors');
  writeFileSync(`${out}/report.json`, JSON.stringify(report, null, 2));
  console.log(`${report.checks.length} UI checks passed. Screenshots: ${out}`);
} finally { await browser.close(); }
