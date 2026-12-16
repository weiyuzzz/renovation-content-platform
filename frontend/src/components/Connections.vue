<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { takeCallback } from '../api/trialCallback'
import { ApiError, errorMessage, request, write, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const path = '/growth/connections'
const csrf = props.session.csrf_token
const tabs = { demo: '全流程演练', douyin: '我的抖音', feishu: '我的飞书' }
type Provider = keyof typeof tabs
type Log = { created_at: string; action: string; outcome: string; after_json: { count?: number; attempts?: number; mode?: string; simulate?: boolean; code?: string; blocked?: boolean } }
type Schedule = { minutes: number; next_seconds: number | null; paused: boolean
  result: { count?: number; total?: number; code?: string; blocked?: boolean; more?: boolean } | null }
type Channel = { saved: { minutes: number; mode: string; result: Schedule['result'] } | null; grant: string; schedule: Schedule | null; mode: 'mock' | 'oauth' | 'startup' | 'off' | 'expired'; busy: boolean; oauth: boolean; remaining: number }
type State = { channels: Record<'feishu' | 'douyin', Channel>; health: { failures: number; free_mb: number; low_disk: boolean }
  available: { feishu: boolean; douyin: boolean }; logs: Log[]; script_id: string | null }
type Preview = { attempts: number; ready: number; ticket: string | null; more: boolean; blocked: boolean;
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
const channel = computed(() => tab.value === 'demo' ? undefined : state.value?.channels[tab.value])
const job = computed(() => channel.value?.schedule)
const minutes = ref(5)
const configured = computed(() => tab.value !== 'demo' && state.value?.available[tab.value])
const connection = computed(() => {
  const item = channel.value
  if (!item) return '正在检查'
  if (item.busy) return '正在读取'
  if (item.mode === 'expired') return '已过期，请重新授权'
  if (item.mode === 'off') return '已断开'
  if (item.mode === 'startup') return configured.value ? '启动凭据待验证' : '未连接'
  return (item.mode === 'mock' ? '模拟已连接' : '已获平台授权') + ' · 剩余约 ' + Math.ceil(item.remaining / 60) + ' 分钟'
})
const scenarios = { first: '首次到访或重放', return: '同号回访', missing: '缺少字段', conflict: '事件冲突' }
const eventConfirmed = ref(false)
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
  eventConfirmed.value = false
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
  if (name === 'wecom') return '企微 · 模拟回调'
  const actions: Record<string, string> = {
    schedule: log.after_json.mode === 'off' ? '停止任务' : '开启任务',
    scheduled: log.after_json.mode === 'mock' ? '定时模拟预检' : '定时平台预检', file: '文件预检', online: '平台读取', mock: '模拟同步',
    authorize: log.after_json.simulate ? '模拟授权' : '发起授权', complete: log.after_json.mode === 'mock' ? '模拟连接' : '授权回调',
    disconnect: '断开连接', apply: log.after_json.mode === 'mock' ? '写入模拟数据' : '确认写入' }
  const label = actions[mode] || '接入操作'
  return (name === 'douyin' ? '抖音' : '飞书') + ' · ' + label
}
function fail(e: unknown) {
  if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
  else error.value = errorMessage(e)
}
let revision = 0
let refreshTimer: number
const offline = ref(false)
async function refresh() {
  const current = ++revision
  try {
    const latest = await request<State>(path)
    if (current !== revision) return
    state.value = latest
    offline.value = false
  } catch (e) {
    if (current !== revision) return
    state.value = undefined
    offline.value = true
    if (e instanceof ApiError && [401, 403].includes(e.status)) fail(e)
  }
}
async function run(action?: () => Promise<void>) {
  if (busy.value) return
  ++revision
  busy.value = true
  error.value = ''
  try { await action?.() } catch (e) { fail(e) }
  await refresh()
  busy.value = false
}
onUnmounted(() => {
  ++revision
  window.clearInterval(refreshTimer)
})
onMounted(() => {
  refreshTimer = window.setInterval(() => {
    if (!document.hidden && !busy.value) refresh()
  }, 30000)
  const callback = takeCallback()
  if (!callback) return run()
  const { provider, code, state } = callback
  selectTab(provider)
  run(async () => {
    const result = await request<{ mode: string }>(path + '/' + provider + '/complete',
      write('POST', { code, state }, csrf))
    message.value = result.mode === 'mock' ? '离线授权完成，可以模拟同步。' : '平台授权完成，可进行只读预检。'
  })
})
function authorize(simulate: boolean) {
  clear()
  run(async () => {
    const result = await request<{ url: string }>(path + '/' + tab.value + '/authorize', write('POST', { simulate }, csrf))
    location.assign(result.url)
  })
}
function schedule(stop: boolean) {
  const current = channel.value
  if (!current || (!stop && !['mock', 'oauth'].includes(current.mode))) return
  const mode = stop ? 'off' : current.mode
  if (mode === 'oauth' && !window.confirm('将在后台定时读取已授权的平台数据，关闭页面仍会运行。确认开启？')) return
  clear()
  run(async () => {
    await request(path + '/' + tab.value + '/schedule',
      write('POST', { confirmed: true, mode, grant: current.grant, minutes: minutes.value }, csrf))
    message.value = stop ? '定时预检已停止。' : '定时预检已开启，可刷新记录查看结果。'
  })
}
function disconnect() {
  if (!window.confirm('断开本次登录的连接？已生成的同步预检将失效。平台侧授权请在平台管理。')) return
  clear()
  run(async () => {
    await request(path + '/' + tab.value + '/disconnect', write('POST', { confirmed: true }, csrf))
    message.value = '已断开本次登录的连接。'
  })
}
function sendEvent(scenario: keyof typeof scenarios) {
  if (!eventConfirmed.value) return
  clear()
  run(async () => {
    const outcomes = { created: '已创建模拟客资。', merged: '同号已合并，保留两次接触。', replayed: '已忽略重复事件。' }
    const data = await request<{ result: keyof typeof outcomes }>(path + '/wecom/events',
      write('POST', { confirmed: true, scenario }, csrf))
    message.value = outcomes[data.result]
  })
}
function demo() {
  if (!confirmed.value && !state.value?.script_id) return
  clear()
  run(async () => {
    const result = await request<{ notice: string; replayed: boolean }>(path + '/demo', write('POST', { confirmed: true }, csrf))
    message.value = (result.replayed ? '已载入原样例，未重复写入。' : '模拟签约已完成。') + result.notice
  })
}
function preview(mode: 'file' | 'online' | 'mock', failure = 'none') {
  clear()
  const suffix = mode === 'file' && tab.value === 'feishu' ? '&table=' + encodeURIComponent(table.value) : ''
  run(async () => {
    report.value = await request<Preview>(path + '/' + tab.value + '/preview?mode=' + mode + suffix + '&failure=' + failure, {
      method: 'POST', headers: { 'X-CSRF-Token': csrf }, body: mode === 'file' ? file.value : undefined,
      signal: AbortSignal.timeout(60000),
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
    <p v-if="offline" role="alert" class="warn">接入状态暂不可用，请检查本机服务并刷新记录。</p>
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
      <template v-if="state?.script_id">
        <div class="line"><h3>企业微信回调模拟</h3><span>离线</span></div>
        <p>首次到访新增一条模拟客资，重复推送自动跳过。再模拟同号回访，核对两次来源。缺少字段与冲突事件应被拒绝。</p>
        <label class="check"><input type="checkbox" v-model="eventConfirmed" :disabled="busy">允许将模拟事件记入样例计划</label>
        <div class="actions">
          <button v-for="(label, key) in scenarios" :key="key" class="button secondary"
            :disabled="busy || !eventConfirmed" @click="sendEvent(key)">{{ label }}</button>
        </div>
      </template>
    </section>
    <section v-else :key="tab" class="directory-surface panel">
      <h2>{{ tab === 'feishu' ? '导入飞书脚本草稿' : '核对抖音作品播放量' }}</h2>
      <p v-if="tab === 'feishu'">表格需包含记录ID、IP标准名、标题、主体内容。可先用「演练 IP 1」。
        <a href="/ips">核对 IP 档案</a>，同一记录有改动时停止写入。</p>
      <p v-else>填写抖音号、作品ID、采集时间和播放量。未登记的作品可预览。
        在 <a href="/ips">IP 档案</a> 绑定账号，完成 <a href="/schedule">排期与发布登记</a> 后可补录发布后第 1、3、7 个北京自然日的数据，已有记录将跳过。</p>
      <div class="line"><h3>授权与同步</h3><strong class="ok">{{ connection }}</strong></div>
      <p>模拟授权只使用合成数据。平台授权需启动时配置应用，仅在本次登录内生效。断开连接不会撤销平台侧授权。</p>
      <div class="actions">
        <button class="button secondary" :disabled="busy || !channel" @click="authorize(true)">模拟授权</button>
        <button class="button secondary" :disabled="busy || !channel?.oauth" @click="authorize(false)">前往{{ tab === 'feishu' ? '飞书' : '抖音' }}授权</button>
        <button v-if="configured || channel?.mode === 'mock'" class="button subtle" :disabled="busy" @click="disconnect">断开连接</button>
      </div>
      <div v-if="channel?.saved" class="panel">
        <p>已保存{{ channel.saved.mode === 'mock' ? '模拟' : '平台' }}预检 · 每 {{ channel.saved.minutes }} 分钟。需重新授权后确认开启，或移除旧计划。</p>
        <p v-if="channel.saved.result">上次结果 · {{ channel.saved.result.code || ('已检查 ' + channel.saved.result.total + ' 条') }}</p>
        <button class="button secondary" :disabled="busy" @click="schedule(true)">移除旧计划</button>
      </div>
      <template v-if="channel?.mode === 'mock'">
        <p>当前为离线模拟。超时最多重试两次，预检后需单独确认写入。</p>
        <div class="actions">
          <button class="button primary" :disabled="busy" @click="preview('mock')">模拟同步</button>
          <button class="button secondary" :disabled="busy" @click="preview('mock', 'once')">模拟超时后重试</button>
          <button class="button secondary" :disabled="busy" @click="preview('mock', 'always')">模拟连续失败</button>
        </div>
      </template>
      <template v-else>
        <p>仅点击后读取{{ tab === 'feishu' ? '多维表格前 100 条记录' : '授权账号前 20 个作品的当前统计' }}。网络异常最多重试两次。</p>
        <button class="button secondary" :disabled="busy || !configured" @click="preview('online')">只读获取并预检</button>
      </template>
      <template v-if="channel?.mode === 'mock' || channel?.mode === 'oauth'">
        <div class="line"><h3>后台定时预检</h3>
          <strong>{{ !job ? '未开启' : job.paused ? '已暂停' : channel.busy ? '读取中' : '已开启 · 每 ' + job.minutes + ' 分钟' }}</strong>
        </div>
        <p>{{ channel.mode === 'mock' ? '仅使用离线样本。' : '将访问授权平台的第一页数据。' }}开启后立即检查一次，关闭页面仍会运行。计划保存在本机。重启后仅恢复登录和授权仍有效的模拟任务。真实连接需重新授权，业务写入仍需确认。</p>
        <p v-if="job && job.next_seconds != null">距下次预检约 {{ Math.ceil(job.next_seconds / 60) }} 分钟 · 刷新查看最新进度</p>
        <p v-if="job?.result" :class="{warn: job.paused}" role="status">
          <template v-if="job.result.code">读取失败 · {{ job.result.code }}，请检查网络与权限后重新开启。</template>
          <template v-else>上次检查 {{ job.result.total }} 条，{{ job.result.blocked ? '存在冲突，请手动预检核对。' : '可写入 ' + job.result.count + ' 条。' }}{{ job.result.more ? '平台还有更多记录。' : '' }}</template>
        </p>
        <div class="actions">
          <template v-if="!job || job.paused">
            <label>检查间隔<select v-model.number="minutes" :disabled="busy"><option :value="5">5 分钟</option><option :value="15">15 分钟</option></select></label>
            <button class="button secondary" :disabled="busy" @click="schedule(false)">{{ job ? '重新开启' : '开启定时预检' }}</button>
          </template>
          <button v-if="job" class="button secondary" :disabled="busy" @click="schedule(true)">停止定时预检</button>
          <button class="button subtle" :disabled="busy" @click="run()">刷新任务</button>
        </div>
      </template>
      <div class="line"><h3>使用个人导出文件</h3><a :href="'/api/v1/workspace' + path + '/' + tab + '/template'" download>下载 CSV 模板</a></div>
      <p>UTF-8 CSV 或单页 XLSX，最多 100 条、1 MB。编号列请设为文本。{{ tab === 'douyin' ? '时间示例 2025-09-21 12:00，默认北京时间。' : '同一张表始终使用相同的来源表标识。' }}</p>
      <form class="actions" @submit.prevent="preview('file')">
        <label v-if="tab === 'feishu'">来源表标识<input type="text" required maxlength="128" pattern="[a-zA-Z0-9._:\-]+" v-model="table" :disabled="busy" @input="clear"></label>
        <label>个人数据文件<input type="file" accept=".csv,.xlsx" required :disabled="busy" @change="pick"></label>
        <button class="button primary" :disabled="busy || !file">预检文件</button>
      </form>
    </section>
    <p v-if="busy" role="status">处理中…</p>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="message" class="inline-message success" role="status">{{ message }}
      <a v-if="message.startsWith('已写入演练库')" :href="tab === 'feishu' ? '/scripts' : '/dashboard'">{{ tab === 'feishu' ? '打开脚本工坊' : '打开运营看板' }}</a>
    </p>
    <section v-if="report" class="directory-surface panel" aria-live="polite">
      <h2>预检结果 · {{ report.items.length }} 条</h2>
      <p v-if="report.attempts > 1">第 {{ report.attempts }} 次读取成功</p>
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
      <template v-if="state">
        <p :class="{ warn: state.health.low_disk }">数据库已连接 · 可用空间 {{ state.health.free_mb }} MB{{ state.health.low_disk ? ' · 空间不足，请及时备份并清理磁盘' : '' }}</p>
        <p v-if="state.health.failures" role="status" class="warn">近 24 小时有 {{ state.health.failures }} 次接入失败，含模拟异常。请核对下方最近 10 条记录后重新操作。</p>
      </template>
      <p v-if="state && !state.logs.length">尚无操作记录。预检和写入后可在这里核对结果。</p>
      <div v-for="(log, i) in state?.logs" :key="i" class="log">
        <time>{{ new Date(log.created_at + 'Z').toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) }}</time>
        <strong>{{ describe(log) }}</strong>
        <span>{{ log.outcome === 'failed' ? '失败 · ' + log.after_json.code : log.after_json.blocked ? '需修正' : log.after_json.count == null ? '完成' : '完成 · ' + log.after_json.count + ' 条' }}<template v-if="log.after_json.attempts"> · 读取 {{ log.after_json.attempts }} 次</template></span>
      </div>
    </section>
  </section>
</template>

<style scoped>
.lab{max-width:1120px;margin:0 auto;display:grid;gap:18px;grid-template-columns:minmax(0,1fr);font-variant-numeric:tabular-nums}
.panel{padding:24px;display:grid;gap:14px;grid-template-columns:minmax(0,1fr)}
h2,h3,p,ol{margin:0}h2{font-size:19px}h3{font-size:16px}p,.log,time{color:#536779;line-height:1.7}
.warn{background:#fff3df;color:#764419;padding:10px 14px;border-radius:6px}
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
select,input:not([type=checkbox]){padding:9px;min-height:44px;border:1px solid #c8d6de;border-radius:5px;max-width:100%;min-width:0}
.check{min-height:44px;gap:9px;cursor:pointer}.check input{width:18px;height:18px;flex-shrink:0}
.results{max-height:440px;overflow:auto}
.row{grid-template-columns:28px 2fr 2fr 1fr}.row b:not(.ok){color:#80552b}
.log{grid-template-columns:1fr 1fr 1fr;font-size:14px;padding:9px 0}
@media(max-width:720px){
  .actions button{min-height:44px}.panel{padding:16px;gap:12px}.switch button{flex:1;padding:10px 2px;font-size:14px}
  li,.row{grid-template-columns:26px minmax(0,1fr);gap:6px}
  li span:last-child,.row :nth-child(n+3){grid-column:2}
  .log{grid-template-columns:1fr 1fr;gap:5px}.log time{grid-column:1/-1}
  .check{font-size:14px}.actions{align-items:stretch;flex-direction:column}.actions a{padding:10px 0}
}
</style>
