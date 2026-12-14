import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright'

const browser = await chromium.launch({ executablePath: process.env.P0_CHROMIUM })
const base = process.env.P0_BROWSER_URL ?? 'http://127.0.0.1:5173'
const template = fileURLToPath(new URL('../../tests/fixtures/draft-v1.json', import.meta.url))
try {
  const page = await browser.newPage({ viewport: {width: 1440, height: 900} })
  const mockCalls = []
  page.on('request', request => { if (request.url().includes('/api/v1/mock/')) mockCalls.push(request.url()) })
  page.setDefaultTimeout(10000)
  await page.goto(base + '/settings/migration')
  await page.getByLabel('账号名').fill('operator')
  await page.getByLabel('密码').fill(process.env.REHEARSAL_PASSWORD)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await page.getByLabel('读取模板文件').setInputFiles(template)
  await page.getByRole('button', { name: '运行预检' }).click()
  await page.getByText(/可导入 1 条/).first().waitFor()
  await page.getByRole('button', { name: '导入草稿' }).click()
  await page.getByText(/新增 1 条草稿/).waitFor()
  await page.setViewportSize({width: 390, height: 844})
  await page.goto(base + '/scripts')
  await page.getByText('演练稿 · 瓷砖验收', { exact: true }).first().waitFor()
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.goto(base + '/settings/users')
  await page.getByRole('button', {name: '新建账号'}).click()
  await page.getByLabel('初始密码').waitFor()
  await page.getByRole('button', {name: '退出', exact: true}).click()
  await page.getByLabel('密码').waitFor()
  assert.deepEqual(mockCalls, [])
  console.log('PASS: account login, file preview, import, mobile scripts, user form and logout without Mock')
} finally {
  await browser.close()
}
