<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ApiError, errorMessage, request, write, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const path = '/growth/connections'
const csrf = props.session.csrf_token
const tabs = { demo: '全流程演练', douyin: '我的抖音', feishu: '我的飞书' }
type Provider = keyof typeof tabs
type Log = { created_at: string; action: string; outcome: string; after_json: { count?: number; code?: string; blocked?: boolean } }
type State = { available: { feishu: boolean; douyin: boolean }; logs: Log[]; script_id: string | null }
type Preview = { ready: number; ticket: string | null; more: boolean; blocked: boolean;
  items: { title: string; detail: string; status: string }[] }
const labels: Record<string, string> = {
  ready: '可写入', skipped: '已导入', conflict: '同一记录内容有变', unknown_ip: '找不到 IP',
  error: '格式错误', exists: '已有播放数据', unmatched: '未登记此作品', outside: '不在采集日内', duplicate: '重复采集节点',
}
const steps = [
  ['飞书 · 脚本', '导入工地走访脚本，审核定稿并预览通知'],
  ['抖音 · 播放', '登记成片，第 1、3、7 日播放量分别为 100、300、700'],
  ['巨量引擎 · 消耗', '消耗 30.12 元，4 张表单，每张 7.53 元'],
  ['企业微信 · 客资', '登记一条表单线索，跟进至签约 10,000 元'],
]
const state = ref<State>()
const tab = ref<Provider>('demo')
const configured = computed(() => tab.value !== 'demo' && state.value?.available[tab.value])
const file = ref<File>()
const table = ref('personal')
const report = ref<Preview>()
const confirmed = ref(false)
const busy = ref(false)
const error = ref('')
const message = ref('')
function clear() {
  confirmed.value = false
  report.value = undefined
  message.value = error.value = ''
}
function selectTab(key: Provider) {
  if (key === tab.value) return
  clear()
  file.value = undefined
  tab.value = key
}
function pick(event: Event) {
  clear()
  file.value = (event.target as HTMLInputElement).files?.[0]
}
function describe(log: Log) {
  const [, name, mode] = log.action.split('.')
  if (name === 'demo') return '全流程演练'
  if (name === 'apply') return '确认写入'
  const label = mode === 'file' ? '文件预检' : mode === 'online' ? '平台读取' : '确认写入'
  return (name === 'douyin' ? '抖音' : '飞书') + ' · ' + label
}
function fail(e: unknown) {
  if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
  else error.value = errorMessage(e)
}
async function run(action?: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await action?.() } catch (e) { fail(e) }
  try { state.value = await request<State>(path) } catch (e) { fail(e) }
  busy.value = false
}
onMounted(() => run())
function demo() {
  if (!confirmed.value && !state.value?.script_id) return
  clear()
  run(async () => {
    const result = await request<{ notice: string; replayed: boolean }>(path + '/demo', write('POST', { confirmed: true }, csrf))
    message.value = (result.replayed ? '已载入原样例，未重复写入。' : '模拟签约已完成。') + result.notice
  })
}
function preview(mode: 'file' | 'online') {
  clear()
  const suffix = mode === 'file' && tab.value === 'feishu' ? '&table=' + encodeURIComponent(table.value) : ''
  run(async () => {
    report.value = await request<Preview>(path + '/' + tab.value + '/preview?mode=' + mode + suffix, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf }, body: mode === 'file' ? file.value : undefined,
      signal: AbortSignal.timeout(30000),
    })
  })
}
function apply() {
  const ticket = report.value?.ticket
  if (!confirmed.value || !ticket) return
  clear()
  run(async () => {
    const result = await request<{ created: number }>(path + '/apply', write('POST', { confirmed: true, ticket }, csrf))
    message.value = '已写入演练库 ' + result.created + (tab.value === 'feishu' ? ' 份脚本草稿。' : ' 条播放记录。')
  })
}
</script>

<template>
  <section class="content-area lab" :aria-busy="busy">
    <header>
      <h1>平台接入</h1>
      <p class="page-description">本机演练库 · 不发布作品、不发送通知、不下单或扣费。请勿上传客户资料、密码或令牌。</p>
    </header>
    <div class="switch" role="group" aria-label="演练方式">
      <button v-for="(label, key) in tabs" :key="key" type="button" :aria-pressed="key === tab"
              :disabled="busy" @click="selectTab(key)">{{ label }}</button>
    </div>
    <section v-if="tab === 'demo'" class="directory-surface panel">
      <h2>从脚本到签约</h2>
      <p>2025 年 9 月 20 日至 27 日 · 使用合成数据，四个平台均离线模拟。</p>
      <ol>
        <li v-for="([name, description], i) in steps" :key="name">
          <span class="num">0{{ i + 1 }}</span><strong>{{ name }}</strong><span>{{ description }}</span>
        </li>
      </ol>
      <label v-if="!state?.script_id" class="check"><input type="checkbox" v-model="confirmed" :disabled="busy">同意在演练库创建独立样例 IP 和业务记录</label>
      <div class="actions">
        <button class="button primary" :disabled="busy || !state || (!confirmed && !state.script_id)" @click="demo">
          {{ state?.script_id ? '复查模拟通知' : '运行全流程演练' }}
        </button>
        <template v-if="state?.script_id">
          <a :href="'/scripts/' + state.script_id">查看脚本与成交</a>
          <a href="/growth?start=2025-09-20&end=2025-09-27">查看同期投放与客资</a>
        </template>
      </div>
    </section>
    <section v-else :key="tab" class="directory-surface panel">
      <h2>{{ tab === 'feishu' ? '导入飞书脚本草稿' : '核对抖音作品播放量' }}</h2>
      <p v-if="tab === 'feishu'">表格需包含记录ID、IP标准名、标题、主体内容。可先用「演练 IP 1」。
        <a href="/ips">核对 IP 档案</a>，同一记录有改动时停止写入。</p>
      <p v-else>填写抖音号、作品ID、采集时间和播放量。未登记的作品可预览。
        在 <a href="/ips">IP 档案</a> 绑定账号，完成 <a href="/schedule">排期与发布登记</a> 后可补录发布后第 1、3、7 个北京自然日的数据，已有记录将跳过。</p>
      <div class="line"><h3>使用个人导出文件</h3><a :href="'/api/v1/workspace' + path + '/' + tab + '/template'" download>下载 CSV 模板</a></div>
      <p>UTF-8 CSV 或单页 XLSX，最多 100 条、1 MB。编号列请设为文本。{{ tab === 'douyin' ? '时间示例 2025-09-21 12:00，默认北京时间。' : '同一张表始终使用相同的来源表标识。' }}</p>
      <form class="actions" @submit.prevent="preview('file')">
        <label v-if="tab === 'feishu'">来源表标识<input type="text" required maxlength="128" pattern="[a-zA-Z0-9._:\-]+" v-model="table" :disabled="busy" @input="clear"></label>
        <label>个人数据文件<input type="file" accept=".csv,.xlsx" required :disabled="busy" @change="pick"></label>
        <button class="button primary" :disabled="busy || !file">预检文件</button>
      </form>
      <div class="line"><h3>已授权应用只读采样</h3><span>{{ configured ? '已配置，授权待验证' : '未配置，可使用文件' }}</span></div>
      <p>仅在点击后读取{{ tab === 'feishu' ? '多维表格前 100 条记录，使用平台记录 ID' : '授权账号前 20 个作品的当前统计' }}。平台凭据只在启动服务时配置。</p>
      <button class="button secondary" :disabled="busy || !configured" @click="preview('online')">只读获取并预检</button>
    </section>
    <p v-if="busy" role="status">处理中…</p>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="message" class="inline-message success" role="status">{{ message }}
      <a v-if="tab !== 'demo'" :href="tab === 'feishu' ? '/scripts' : '/dashboard'">{{ tab === 'feishu' ? '打开脚本工坊' : '打开运营看板' }}</a>
    </p>
    <section v-if="report" class="directory-surface panel" aria-live="polite">
      <h2>预检结果 · {{ report.items.length }} 条</h2>
      <p v-if="report.more">平台还有更多记录，本次仅核对第一页。</p>
      <p>{{ report.blocked ? '本批有冲突或错误，全部暂停写入。请修正后重新预检。' : '可写入 ' + report.ready + ' 条，其余跳过。' }}</p>
      <div class="results">
        <div v-for="(item, i) in report.items" :key="i" class="row">
          <span>{{ i + 1 }}</span><strong>{{ item.title }}</strong><span>{{ item.detail }}</span>
          <b :class="{ ok: item.status === 'ready' }">{{ labels[item.status] }}</b>
        </div>
      </div>
      <div v-if="report.ticket" class="actions">
        <label class="check"><input type="checkbox" v-model="confirmed">已核对，写入本机演练库（5 分钟内有效）</label>
        <button class="button primary" :disabled="busy || !confirmed" @click="apply">确认写入 {{ report.ready }} 条</button>
      </div>
    </section>
    <section class="directory-surface panel">
      <div class="line top"><h2>我的接入记录</h2><button class="button subtle" :disabled="busy" @click="run()">刷新记录</button></div>
      <p v-if="!state?.logs.length">尚无操作记录。预检和写入后可在这里核对结果。</p>
      <div v-for="(log, i) in state?.logs" :key="i" class="log">
        <time>{{ new Date(log.created_at + 'Z').toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) }}</time>
        <strong>{{ describe(log) }}</strong>
        <span>{{ log.outcome === 'failed' ? '失败 · ' + log.after_json.code : log.after_json.blocked ? '需修正' : '完成 · ' + log.after_json.count + ' 条' }}</span>
      </div>
    </section>
  </section>
</template>

<style scoped>
.lab{max-width:1120px;margin:0 auto;display:grid;gap:18px;grid-template-columns:minmax(0,1fr);font-variant-numeric:tabular-nums}
.panel{padding:24px;display:grid;gap:14px;grid-template-columns:minmax(0,1fr)}
h2,h3,p,ol{margin:0}h2{font-size:19px}h3{font-size:16px}p,.log,time{color:#536779;line-height:1.7}
.switch,.actions,.line,.check{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.switch{gap:0;border-bottom:1px solid #d7e1e8}
.switch button{border:0;background:transparent;font-weight:600;color:#516577;padding:12px 18px;min-height:46px;border-bottom:3px solid transparent}
.switch button[aria-pressed=true]{color:#234c67;background:#e9f1f6;border-color:#365d79}
.line{justify-content:space-between;border-top:1px solid #dde6eb;padding-top:18px;margin-top:4px}
.top{padding:0;border:0;margin:0}
ol{padding:0;list-style:none}
li,.row,.log{display:grid;grid-template-columns:34px 165px 1fr;align-items:center;gap:10px;border-bottom:1px solid #e2e9ee;padding:15px 0;overflow-wrap:anywhere}
.num,.ok,a{color:#235875;font-weight:600}
a{text-decoration:underline;text-underline-offset:4px}
.actions{align-items:end}.actions label:not(.check){display:grid;gap:8px;min-width:0;max-width:100%}
input:not([type=checkbox]){padding:9px;min-height:44px;border:1px solid #c8d6de;border-radius:5px;max-width:100%;min-width:0}
.check{min-height:44px;gap:9px;cursor:pointer}.check input{width:18px;height:18px;flex-shrink:0}
.results{max-height:440px;overflow:auto}
.row{grid-template-columns:28px 2fr 2fr 1fr}.row b:not(.ok){color:#80552b}
.log{grid-template-columns:1fr 1fr 1fr;font-size:14px;padding:9px 0}
@media(max-width:720px){
  .panel{padding:16px;gap:12px}.switch button{flex:1;padding:10px 2px;font-size:14px}
  li,.row{grid-template-columns:26px minmax(0,1fr);gap:6px}
  li span:last-child,.row :nth-child(n+3){grid-column:2}
  .log{grid-template-columns:1fr 1fr;gap:5px}.log time{grid-column:1/-1}
  .check{font-size:14px}.actions{align-items:stretch;flex-direction:column}.actions a{padding:10px 0}
}
</style>
