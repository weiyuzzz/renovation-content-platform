import { execFileSync } from 'node:child_process'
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
  const root = base + '/api/v1/workspace'
  const { csrf_token } = await (await page.request.get(root + '/auth/session')).json()
  async function api(path, data, method = 'POST') {
    const response = await page.request.fetch(root + path, {
      method: data ? method : 'GET', data, headers: { 'X-CSRF-Token': csrf_token },
    })
    assert.ok(response.ok(), path + ' ' + response.status())
    return response.json()
  }
  const [script] = (await api('/scripts')).items
  const transition = '/scripts/' + script.id + '/transitions'
  await api(transition, { action: 'submit', expected_revision: 1 })
  const approved = await api(transition, { action: 'approve', expected_revision: 2 })
  const plan = await api('/schedule', {
    version_id: approved.versions[0].id, scheduled_at: '2025-09-01T11:00:00+08:00',
  })
  await page.goto(base + '/schedule/' + plan.id)
  await page.getByLabel('抖音视频 ID').fill('rc3-test')
  await page.getByLabel('成片链接').fill('https://douyin.example/demo')
  await page.getByLabel('实际发布时间').fill('2025-09-01T11:00')
  await page.getByLabel(/需要投放/).check()
  await page.getByRole('button', { name: '确认登记发布' }).click()
  await page.getByText('已创建投放计划占位').waitFor()
  const { video } = await api('/schedule/' + plan.id + '/publication')
  for (const day of [1, 3, 7]) {
    await api('/published-videos/' + video.id + '/metrics/' + day, {
      observed_at: '2025-09-0' + (1 + day) + 'T11:00:00+08:00', views: day * 100,
    }, 'PUT')
  }
  const period = '?start=2025-09-01&end=2025-09-01'
  const stats = await api('/dashboard' + period)
  assert.equal(stats.published, 1)
  assert.deepEqual(stats.playback.map(slot => slot.views), ['100', '300', '700'])
  await page.goto(base + '/dashboard' + period)
  await page.getByText('700.00', {exact:true}).first().waitFor()
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  console.log('PASS: import, review, schedule, mobile publication, playback and dashboard reconciliation')
  await page.goto(base + '/growth')
  await page.getByRole('button', {name:/瓷砖验收/}).click()
  await page.getByLabel('计划名').fill('秋日演练')
  await page.getByLabel('区域', {exact:true}).fill('杭州')
  await page.getByLabel('预算（元）').fill('1000')
  await page.getByLabel('计划开始').fill('2025-09-01')
  await page.getByLabel('计划结束').fill('2025-09-30')
  await page.getByRole('button', {name:'保存计划'}).click()
  await page.getByText(/已保存计划/).waitFor()
  await page.getByLabel('客户姓名').fill('演练客户')
  await page.getByLabel('模拟手机号').fill('13900000001')
  await page.getByLabel('接触日期').fill('2025-09-01')
  await page.getByLabel('来源关联').selectOption({label:'秋日演练'})
  await page.getByRole('button', {name:'登记客资'}).click()
  await page.getByText(/139\*{4}0001/).waitFor()
  await page.getByRole('button', {name:'记录跟进'}).click()
  await page.getByLabel('跟进人').fill('小王')
  await page.getByLabel('跟进阶段').selectOption('签约')
  await page.getByLabel('签约日期').fill('2025-09-09')
  await page.getByLabel('成交金额').fill('10000')
  await page.getByLabel('设计师').fill('小李')
  await page.getByRole('button', {name:'保存跟进'}).click()
  await page.getByText(/已保存跟进/).waitFor()
  await page.getByLabel('统计开始').fill('2025-09-01')
  await page.getByLabel('统计结束').fill('2025-09-30')
  await page.getByLabel('表单成本上限').fill('7.52')
  await page.getByRole('button', {name:'查询',exact:true}).click()
  await page.getByText('1 / 1',{exact:true}).waitFor()
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  console.log('PASS: pending plan to CRM, signed deal, attribution at mobile width')
  await page.getByRole('button', {name:'跟进历史'}).click()
  await page.getByText(/小王 · 签约/).waitFor()
  await page.getByLabel('手机号精确查找').fill('13900000001')
  const search = page.waitForResponse(r => r.url().includes('/leads/search'))
  await page.getByRole('button', {name:'查找客资'}).click()
  assert.equal((await search).status(), 200)
  await page.getByRole('button', {name:'编辑计划'}).click()
  await page.getByLabel('台账状态').selectOption('paused')
  await page.getByRole('button', {name:'保存调整'}).click()
  await page.getByText(/秋日演练 · 抖音本地推 · 杭州 · 暂停/).waitFor()
  const workbook = execFileSync('python', ['-c', `
from io import BytesIO
import sys
from openpyxl import Workbook
book = Workbook()
book.active.append(["日期", "计划名", "消耗", "曝光", "点击", "表单数"])
book.active.append(["2025-09-01", "秋日演练", 30.12, 100, 10, 4])
out = BytesIO()
book.save(out)
sys.stdout.buffer.write(out.getvalue())
`])
  await page.getByLabel(/每日消耗/).setInputFiles({
    name:'daily.xlsx', mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer:workbook,
  })
  await page.getByRole('button',{name:'预检消耗'}).click()
  await page.getByText(/可导入 1 行.*7.53/).waitFor()
  await page.getByRole('button',{name:'确认导入消耗'}).click()
  await page.getByRole('button',{name:'查看批次明细'}).click()
  await page.getByText(/批次 .*第 2 行/).waitFor()
  await page.getByLabel('归因维度').selectOption('campaign')
  await page.getByText(/有效线索成本 ¥30.12/).waitFor()
  assert.equal(await page.getByText(/真实获客成本/).count(), 0)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.setViewportSize({width:1440,height:900})
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  console.log('PASS: history, masked lookup, ledger update, spend preview, batch detail and campaign cost')
  await page.setViewportSize({width:390,height:844})
  await page.getByText(/超出试算上限/).waitFor()
  await page.getByText(/有效转签约 100.00%/).waitFor()
  await page.getByText('批量导入客资', {exact:true}).click()
  const contacts = execFileSync('python', ['-c', `
from io import BytesIO
import sys
from openpyxl import Workbook
book = Workbook()
book.active.append(["手机号", "姓名", "意向楼盘", "意向工艺", "来源类型", "接触日期", "计划名", "来源记录号"])
book.active.append(["13900000001", "演练客户", None, None, "表单", "2025-09-02", "秋日演练", "event-1"])
out = BytesIO()
book.save(out)
sys.stdout.buffer.write(out.getvalue())
`])
  await page.getByLabel('客资工作簿').setInputFiles({
    name:'leads.xlsx', mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer:contacts,
  })
  await page.getByRole('button',{name:'预检客资'}).click()
  await page.getByText(/预计新增 0 人，追加 1 次接触/).waitFor()
  await page.getByRole('button',{name:'确认导入客资'}).click()
  await page.getByText(/已处理客资/).waitFor()
  await page.getByText('2 次接触',{exact:true}).waitFor()
  await page.getByLabel('选入导出').check()
  await page.getByRole('button',{name:/导出本页所选/}).click()
  const download = page.waitForEvent('download')
  await page.getByRole('button',{name:'确认脱敏导出'}).click()
  assert.equal((await download).suggestedFilename(), 'masked-leads.xlsx')
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.getByText('2 次接触',{exact:true}).click()
  await page.getByText(/2025-09-02 · 表单 · 秋日演练/).waitFor()
  for (let i=0; i<20; i++) {
    await api('/growth/campaigns', {video_id:video.id, name:'目录样本'+i, platform:'千川',
      area:'演练', starts:'2025-09-01', ends:'2025-09-30', budget:'10.00'})
  }
  await page.setViewportSize({width:360,height:780})
  await page.getByRole('button', {name:'查询',exact:true}).click()
  await page.getByRole('button',{name:'下页计划'}).click()
  await page.getByText(/计划第 2 页 · 1 条/).waitFor()
  await page.getByText(/超出试算上限/).waitFor()
  await page.getByLabel('计划目录').fill('秋日演练')
  await page.getByLabel('仅待填计划成片').check()
  await page.getByRole('button', {name:'查询',exact:true}).click()
  await page.getByText(/计划第 1 页 · 1 条/).waitFor()
  await page.getByText(/成片第 1 页 · 0 条/).waitFor()
  await page.getByText(/秋日演练 · 抖音本地推 · 杭州 · 暂停/).waitFor()
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  console.log('PASS: mobile directory pages, pending filter, totals and on-demand touches')
  await page.goto(base + '/scripts/' + script.id)
  await page.getByText('查看脚本关联成交').click()
  await page.getByText(/秋日演练.*2025-09-01 接触.*2025-09-09 签约/).waitFor()
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  console.log('PASS: mobile alert, cohort, contact merge, confirmed masked export and script deal trace')
  await page.setViewportSize({width:1440,height:900})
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
