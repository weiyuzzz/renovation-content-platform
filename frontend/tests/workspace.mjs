import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium, devices } from 'playwright'

const base = process.env.P0_BROWSER_URL ?? 'http://127.0.0.1:5173'
const artifacts = process.env.P0_BROWSER_ARTIFACTS
const username = 'mock_browser_' + Date.now()
const displayName = '【测试】浏览器编导'
const browser = await chromium.launch({ executablePath: process.env.P0_CHROMIUM })
const desktop = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const mobile = await browser.newContext({ ...devices['iPhone 13'], defaultBrowserType: 'chromium' })

async function screenshot(page, filename) {
  if (!artifacts) return
  await mkdir(artifacts, { recursive: true })
  await page.screenshot({ path: join(artifacts, filename), fullPage: true })
}

async function fit(page) {
  const [viewport, documentWidth] = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth])
  assert.ok(documentWidth <= viewport, `页面横向溢出 ${documentWidth}px，视口 ${viewport}px`)
}

async function login(page, path, name) {
  await page.goto(base + path)
  await page.getByRole('heading', { name: '登录工作台' }).waitFor()
  const enter = page.getByRole('button', { name: '进入工作台' })
  await enter.waitFor()
  if (name) {
    const shortcut = page.getByRole('radio', { name: new RegExp(name) })
    if (await shortcut.count()) {
      await shortcut.check()
    } else {
      await page.getByRole('button', { name: '更多测试账号' }).click()
      const chooser = page.getByLabel('选择其他账号')
      const option = chooser.locator('option').filter({ hasText: name })
      await option.waitFor({ state: 'attached' })
      await chooser.selectOption(await option.getAttribute('value'))
    }
  }
  await enter.click()
}

try {
  const operator = await desktop.newPage()
  await login(operator, '/settings/users')
  await operator.getByRole('heading', { name: '用户与授权' }).waitFor()
  await fit(operator)
  await operator.getByRole('button', { name: '新建测试账号' }).click()
  await operator.getByLabel('账号名', { exact: true }).fill(username)
  await operator.getByLabel('显示名称').fill(displayName)
  await operator.getByRole('checkbox', { name: '编导', exact: true }).check()
  await operator.getByRole('checkbox', { name: '【测试】装修 IP 01', exact: true }).check()
  await screenshot(operator, 'users-desktop-edit.png')
  await operator.getByRole('button', { name: '保存账号' }).click()
  await operator.getByText('测试账号已保存。').waitFor()

  const author = await mobile.newPage()
  await login(author, '/ips', username)
  const first = author.getByRole('button', { name: '查看档案 【测试】装修 IP 01' })
  const second = author.getByRole('button', { name: '查看档案 【测试】装修 IP 02' })
  await first.waitFor()
  assert.equal(await second.count(), 0)
  await fit(author)

  const editor = await desktop.newPage()
  await editor.goto(base + '/settings/users')
  await editor.getByRole('searchbox', { name: '账号名或显示名称' }).fill(username)
  await editor.getByRole('button', { name: '编辑 ' + displayName }).click()
  await editor.getByRole('checkbox', { name: '【测试】装修 IP 01', exact: true }).uncheck()
  await editor.getByRole('checkbox', { name: '【测试】装修 IP 02', exact: true }).check()
  await editor.getByRole('button', { name: '保存账号' }).click()
  await editor.getByText('授权已保存。该账号需要重新登录。').waitFor()
  await author.reload()
  await author.getByRole('heading', { name: '登录工作台' }).waitFor()
  await login(author, '/ips', username)
  await second.waitFor()
  assert.equal(await first.count(), 0)
  await author.goto(base + '/settings/users')
  await author.getByText('当前角色没有用户与授权管理权限。').waitFor()

  await editor.getByRole('button', { name: '编辑 ' + displayName }).click()
  await editor.getByRole('combobox', { name: '账号状态', exact: true }).selectOption({ label: '停用' })
  await editor.getByRole('button', { name: '保存账号' }).click()
  await editor.getByText('授权已保存。该账号需要重新登录。').waitFor()
  await author.reload()
  await author.getByRole('heading', { name: '登录工作台' }).waitFor()
  await author.getByRole('button', { name: '更多测试账号' }).click()
  await author.getByLabel('选择其他账号').waitFor()
  assert.equal(await author.getByRole('radio', { name: new RegExp(username) }).count(), 0)
  assert.equal(await author.locator('option').filter({ hasText: username }).count(), 0)

  await editor.getByRole('link', { name: '操作审计' }).click()
  await editor.getByLabel('操作代码').fill('workspace.user_update')
  await editor.getByRole('button', { name: '查询日志' }).click()
  await editor.locator('summary').filter({ hasText: '授权变更' }).first().click()
  await editor.getByText(/变更后.*编导/).first().waitFor()

  await login(author, '/settings/users')
  await author.getByRole('heading', { name: '用户与授权' }).waitFor()
  await author.getByRole('button', { name: '新建测试账号' }).click()
  await author.getByRole('heading', { name: '新建测试账号' }).waitFor()
  await fit(author)
  await screenshot(author, 'users-mobile-edit.png')
  await author.getByRole('button', { name: '取消' }).click()

  for (const [path, heading] of [
    ['/benchmark', '对标库'], ['/topics', '选题池'], ['/settings/words', '合规词库'], ['/settings/migration', '飞书迁移'],
  ]) {
    await author.goto(base + path)
    await author.getByRole('heading', { name: heading, exact: true }).waitFor()
    await fit(author)
  }
  await author.getByRole('button', { name: '运行预检' }).click()
  await author.getByRole('heading', { name: '预检报告' }).waitFor()
  console.log('PASS: desktop/mobile account management, live session revocation, audit and P0 navigation')
} finally {
  await browser.close()
}
