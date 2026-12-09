// BeanLog private-alpha UI acceptance through the Atlas proxy (fictional data only; not part of CI).
// Run from a scratch directory with playwright-core installed and system Chrome:
//   BASE=http://beanlog.localhost:8080 SHOTS=/tmp/shots node alpha-ui-acceptance.mjs
// Expects the fictional coffee "Fictional Alpha Lot" created by scripts/alpha_acceptance.py seed.
import { chromium } from 'playwright-core'
const BASE = process.env.BASE, SHOTS = process.env.SHOTS
const errors = [], failed = [], res = []
const note = (id, ok, m = '') => { res.push(ok); console.log(ok ? 'PASS' : 'FAIL', id, m) }
const browser = await chromium.launch({ channel: 'chrome', headless: true })
async function ctx(opts) {
  const c = await browser.newContext(opts); const p = await c.newPage()
  p.on('console', m => { if (m.type() === 'error') errors.push(`${p.url()} ${m.text()}`) })
  p.on('pageerror', e => errors.push(`${p.url()} PAGEERROR ${e.message}`))
  p.on('response', r => { if (r.status() >= 400) failed.push(`${r.status()} ${r.url()}`) })
  return p
}
for (const [name, opts] of Object.entries({
  'desktop-light': { viewport: { width: 1440, height: 900 }, colorScheme: 'light' },
  'desktop-dark': { viewport: { width: 1440, height: 900 }, colorScheme: 'dark' },
  'mobile-light': { viewport: { width: 390, height: 844 }, colorScheme: 'light', isMobile: true, hasTouch: true },
  'mobile-dark': { viewport: { width: 390, height: 844 }, colorScheme: 'dark', isMobile: true, hasTouch: true },
})) {
  const p = await ctx(opts)
  await p.goto(BASE + '/', { waitUntil: 'networkidle' })
  const bodyText = await p.locator('body').innerText()
  note(`${name} overview renders`, bodyText.length > 50 && !/Not Found|Something went wrong/i.test(bodyText))
  await p.screenshot({ path: `${SHOTS}/overview-${name}.png`, fullPage: true })
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
  note(`${name} no horizontal overflow (overview)`, !overflow)
  await p.goto(BASE + '/library', { waitUntil: 'networkidle' })
  note(`${name} library lists the fictional coffee`, (await p.locator('body').innerText()).includes('Fictional Alpha Lot'))
  await p.screenshot({ path: `${SHOTS}/library-${name}.png`, fullPage: true })
  await p.goto(BASE + '/coffees/1', { waitUntil: 'networkidle' })
  note(`${name} coffee detail deep link`, (await p.locator('body').innerText()).includes('Fictional Alpha Lot'))
  await p.reload({ waitUntil: 'networkidle' })
  note(`${name} refresh on deep route keeps the page`, p.url().endsWith('/coffees/1') && (await p.locator('body').innerText()).includes('Fictional Alpha Lot'))
  if (name === 'desktop-light') {
    await p.screenshot({ path: `${SHOTS}/coffee-detail-${name}.png`, fullPage: true })
    for (const [route, label] of [['/inventory', 'inventory'], ['/lab', 'lab'], ['/journal', 'journal'], ['/intelligence', 'intelligence'], ['/roasters', 'roasters']]) {
      await p.goto(BASE + route, { waitUntil: 'networkidle' })
      const t = await p.locator('body').innerText()
      note(`navigate ${label}`, t.length > 50 && !/Something went wrong/i.test(t))
      if (label === 'intelligence') { await p.screenshot({ path: `${SHOTS}/intelligence-${name}.png`, fullPage: true }); note('intelligence reflects the fictional bag', /Fictional|232|18/i.test(t)) }
      if (label === 'inventory') await p.screenshot({ path: `${SHOTS}/inventory-${name}.png`, fullPage: true })
    }
    await p.goto(BASE + '/no-such-page', { waitUntil: 'networkidle' })
    note('unknown client route shows the in-app not-found page', /does not exist/i.test(await p.locator('body').innerText()))
  }
  await p.context().close()
}
console.log('console errors:', errors.length, errors.slice(0, 5)); console.log('failed requests:', failed.length, failed.slice(0, 8))
await browser.close()
process.exit(res.every(Boolean) ? 0 : 1)
