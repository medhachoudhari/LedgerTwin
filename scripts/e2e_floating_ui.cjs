/**
 * Optional browser end-to-end check of the Floating-Rate Verification workflow on a SYNTHETIC loan.
 *
 * Needs a running backend (with a throwaway database) and the Vite dev server, plus Playwright available to Node
 * (`npm i -D playwright` or a global install; it is not a dependency of the project):
 *
 *   BASE_URL=http://localhost:5173 node scripts/e2e_floating_ui.cjs
 *
 * It registers a throwaway user, so run it only against a disposable database. Exit code 0 = every step passed.
 */
const { chromium } = require('playwright')

const BASE = process.env.BASE_URL || 'http://localhost:5173'
const SHOTS = process.env.SHOT_DIR || ''
const CID = 'SYN-UI-E2E'
const LETTER = `SANCTION LETTER (SYNTHETIC SAMPLE)
1.1 Sanctioned amount: Rs. 10,00,000.00 for a tenure of 2 years.
2.1 The rate of interest is linked to the Repo Rate plus a spread of 3.00% per annum.
2.2 The rate shall be reset quarterly. The first reset will be effective on 01/04/2025. On each reset the EMI will be revised.
2.3 Interest shall be calculated on the basis of actual number of days elapsed over a year of 365 days.
`
const BM = 'benchmark_name,effective_date,rate_percent,source_reference\nSYN-REPO,2025-01-01,6.50,SYNTHETIC p1\nSYN-REPO,2025-04-01,6.25,SYNTHETIC p2\nSYN-REPO,2025-07-01,6.00,SYNTHETIC p3\n'
let step = 0
const log = (m) => console.log(`[${String(++step).padStart(2, '0')}] ${m}`)
const must = (c, m) => { if (!c) throw new Error('ASSERT FAILED: ' + m) }

;(async () => {
  const browser = await chromium.launch()
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
  const page = await ctx.newPage()
  const problems = []
  page.on('pageerror', (e) => problems.push('pageerror: ' + e.message))
  page.on('console', (m) => { if (m.type() === 'error' && !/404 \(Not Found\)/.test(m.text())) problems.push('console: ' + m.text()) })
  const shot = (n) => SHOTS && page.screenshot({ path: `${SHOTS}/${n}.png` })
  const api = ctx.request
  const j = async (r) => { if (!r.ok()) throw new Error(`${r.url()} ${r.status()} ${await r.text()}`); return r.json() }

  // sign up through the real API (first user = admin), create the loan record the UI would otherwise need a form for
  const email = `e2e.${Date.now()}@example.test`
  const user = await j(await api.post(BASE + '/api/v1/auth/register', { data: { email, full_name: 'E2E User', password: 'correct-horse-42' } }))
  await j(await api.post(BASE + '/api/v1/contracts', { data: {
    contract_id: CID, principal_amount: '1000000.00', annual_interest_rate: '0.095', tenure_months: 24, disbursement_date: '2025-01-01',
    first_payment_date: '2025-02-01', payment_frequency: 'MONTHLY', currency: 'INR', day_count_convention: 'ACT_365',
    rounding_policy: { rounding_mode: 'ROUND_HALF_UP', monetary_precision: 2 }, payment_allocation_order: 'FEES_INTEREST_PRINCIPAL', applicable_fees: [] } }))
  await page.addInitScript(([id, cid]) => { localStorage.setItem(`lt.registry.${id}`, JSON.stringify([cid])); localStorage.setItem(`lt.activeContract.${id}`, JSON.stringify(cid)) }, [String(user.id), CID])
  await page.goto(BASE + '/floating-rate'); await page.waitForSelector('text=Floating-Rate Verification')
  await page.waitForSelector('role=tab')
  log('opened /floating-rate'); must(await page.locator('role=tab').count() === 8, 'eight workflow tabs')

  await page.setInputFiles('input[type=file]', { name: 'bm.csv', mimeType: 'text/csv', buffer: Buffer.from(BM) })
  await page.click('button:has-text("Import")'); await page.waitForSelector('text=Effective from')
  must(await page.locator('figure, [role=img]').first().isVisible(), 'benchmark chart visible'); log('benchmark CSV imported, history table and chart shown'); await shot('1_benchmarks')

  await page.click('role=tab[name=/Documents/]')
  await page.getByLabel('Document type').selectOption('SANCTION_LETTER')
  await page.setInputFiles('input[type=file]', { name: 'sanction.txt', mimeType: 'text/plain', buffer: Buffer.from(LETTER) })
  await page.click('button:has-text("Upload")'); await page.waitForSelector('text=Proposed terms: sanction.txt')
  await page.locator('text=Show source text').first().click(); await page.waitForSelector('mark'); log('document uploaded; proposal source text highlighted')
  const cards = page.locator('li:has(button:has-text("Accept"))')
  for (let i = 0; i < await cards.count(); i++) {
    const card = cards.nth(i); const label = await card.locator('span.font-semibold').first().innerText()
    if (!['Benchmark', 'Spread over benchmark (%)', 'Day-count convention', 'Reset frequency (months)', 'Reset date', 'Effect of a reset'].includes(label)) continue
    if (label === 'Benchmark') await card.getByLabel(/Value to use/).fill('SYN-REPO')
    await card.locator('button:has-text("Accept")').click(); await page.waitForTimeout(200)
  }
  await page.click('button:has-text("Create draft terms from accepted")'); await page.waitForSelector('text=Draft · v1'); log('draft terms created from accepted proposals')

  await page.getByLabel('Benchmark reference lag (days)').fill('0')
  await page.getByLabel('Rate before the first reset').selectOption('BENCHMARK_AT_DISBURSEMENT')
  await page.click('button:has-text("Save as draft")'); await page.waitForSelector('text=Draft · v2')
  await page.click('button:has-text("Confirm these terms")'); await page.waitForSelector('text=Confirmed · v2')
  await page.waitForSelector('text=Version history'); must(await page.locator('text=/v1/').count() > 0, 'version history lists v1'); log('terms completed and confirmed; version history visible'); await shot('2_terms')

  await page.click('role=tab[name=/Ledger/]')
  await page.click('button:has-text("Generate from confirmed terms")'); await page.waitForSelector('text=Expected floating-rate ledger')
  await page.locator('table tbody tr').nth(3).click(); await page.waitForSelector('text=Calculation trace')
  must(await page.locator('text=Benchmark + spread').count() > 0, 'trace shows the benchmark basis'); log('ledger generated; calculation trace opened'); await shot('3_ledger_trace')

  // statement with an injected fault: the July reset is not applied for one period
  const led = await j(await api.get(BASE + `/api/v1/contracts/${CID}/floating-ledger`))
  const lines = []
  for (const r of led.rows.slice(0, 8)) {
    const days = (new Date(r.due_date) - new Date(r.period_start)) / 86400000
    const rate = r.instalment_number === 7 ? 0.0925 : Number(r.rate_at_period_start)
    lines.push(`INT-${r.instalment_number},${r.due_date},${r.due_date},INTEREST_CHARGE,${(Number(r.opening_balance) * rate * days / 365).toFixed(2)},INR,SYNTHETIC`)
    if (r.instalment_number <= 6) lines.push(`PAY-${r.instalment_number},${r.due_date},${r.due_date},PAYMENT,${r.instalment_number === 5 ? '40000.00' : r.scheduled_payment},INR,SYNTHETIC`)
  }
  lines.push('FEE-X,2025-04-20,2025-04-20,FEE_CHARGE,600.00,INR,SYNTHETIC unexpected fee')
  await j(await api.post(BASE + `/api/v1/contracts/${CID}/transactions/import`, { multipart: { file: { name: 'stmt.csv', mimeType: 'text/csv',
    buffer: Buffer.from('external_reference,transaction_date,value_date,transaction_type,amount,currency,description\n' + lines.join('\n') + '\n') } } }))

  await page.fill('input[type=date]', '2025-09-15'); await page.click('button:has-text("Run verification")'); await page.waitForSelector('text=Interest by instalment period')
  must(await page.locator('text=Still at the previous rate').count() > 0, 'reset check flags the July reset'); must(await page.locator('svg.recharts-surface').count() >= 2, 'interest charts rendered')
  log('verification run; reset check and charts shown'); await shot('4_verification')

  await page.click('role=tab[name=/Payments/]'); await page.fill('input[type=date]', '2025-09-15'); await page.click('button:has-text("Run comparison")')
  await page.waitForSelector('text=Implied by matched payments')
  must(await page.locator('text=Unsupported by available evidence').count() > 0, 'unsupported fee classified'); log('payments compared; three-way classification shown'); await shot('5_payments')

  await page.click('role=tab[name=/Explanations/]'); await page.click('button:has-text("Test explanations")'); await page.waitForSelector('text=Fits all observed periods')
  must(await page.locator('text=applied at the next instalment date').count() > 0, 'late-reset hypothesis present'); log('explanations tested'); await shot('6_explanations')

  await page.click('role=tab[name=/Financial impact/]'); await page.waitForSelector('text=Month-wise verified difference')
  must(await page.locator('svg.recharts-surface').count() >= 1, 'impact chart rendered'); log('impact shown with chart'); await shot('7_impact')

  await page.click('role=tab[name=/Audit report/]'); await page.click('button:has-text("Generate report")'); await page.waitForSelector('text=Download HTML')
  const [dl] = await Promise.all([page.waitForEvent('download'), page.click('button:has-text("Download HTML")')])
  must(/^FAR-.*\.html$/.test(dl.suggestedFilename()), 'report downloaded'); log('report generated and downloaded: ' + dl.suggestedFilename())
  await page.reload(); await page.waitForSelector('text=Floating-Rate Verification'); await page.click('role=tab[name=/Audit report/]'); await page.waitForSelector('text=Latest stored report')
  log('after reload the stored report is shown again'); await shot('8_report')

  // a read-only user sees disabled actions
  const viewerCtx = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  const viewerApi = viewerCtx.request
  const vEmail = `viewer.${Date.now()}@example.test`
  const v = await j(await viewerApi.post(BASE + '/api/v1/auth/register', { data: { email: vEmail, full_name: 'Viewer', password: 'correct-horse-42' } }))
  const users = await j(await api.get(BASE + '/api/v1/auth/users'))
  await j(await api.patch(BASE + `/api/v1/auth/users/${users.users.find((u) => u.email === vEmail).id}`, { data: { role: 'viewer' } }))
  const vp = await viewerCtx.newPage()
  await vp.addInitScript(([id, cid]) => { localStorage.setItem(`lt.registry.${id}`, JSON.stringify([cid])); localStorage.setItem(`lt.activeContract.${id}`, JSON.stringify(cid)) }, [String(v.id), CID])
  await vp.goto(BASE + '/floating-rate'); await vp.click('role=tab[name=/Audit report/]'); await vp.waitForSelector('text=Latest stored report')
  must(await vp.locator('button:has-text("Generate report")').isDisabled(), 'viewer cannot generate reports'); log('viewer role: write actions disabled, stored report readable')

  // mobile layout
  await page.setViewportSize({ width: 390, height: 844 }); await page.click('role=tab[name=/Contract terms/]')
  must(!(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)), 'no horizontal overflow at 390px'); log('390px layout has no horizontal overflow')

  must(problems.length === 0, 'browser problems: ' + JSON.stringify(problems))
  log('ALL STEPS PASSED'); await browser.close()
})().catch((e) => { console.error('FAIL:', e.message); process.exit(1) })
