<script setup lang="ts">
import { ref, watch } from 'vue'
import BusinessReport from "./BusinessReport.vue"
import LeadTouches from "./LeadTouches.vue"
import LeadImport from "./LeadImport.vue"
import { download, ApiError, errorMessage, request, write, type Session } from '../api/workspace'

const reminderLabels = {overdue:'已逾期',today:'今日待跟进',later:'明日及以后',unset:'未安排'}
type Reminder = keyof typeof reminderLabels
const reminder = ref<Reminder | ''>('')
const reportRevision = ref(0)
type Lead = { reminder:Reminder|null; assignee_id:string|null; id:string; name:string; phone:string; estate:string; craft:string; revision:number; touch_count:number;
  stage:string; valid:boolean; signed_on:string|null; amount:string|null; designer:string|null; staff:string|null; next_at:string|null }
type HistoryItem = Pick<Lead,'revision'|'stage'|'staff'|'next_at'|'valid'|'signed_on'|'amount'|'designer'> & {created_at:string}
type Metrics = { label:string; video_id?:string; account_id?:string; ip_id?:string; campaign_id?:string|null; count:number; valid:number; deals:number; cost:string; lead_cost:string|null; acquisition_cost?:string|null }
const props = defineProps<{ session:Session; generation:number; period:string; videos:Map<string,string>; plans:{name:string; id:string}[] }>()
const emit = defineEmits<{ sessionExpired:[] }>()
const roles = props.session.user.roles
const csrf = props.session.csrf_token
const edit = !!(roles.operator || roles.lead_staff)
const analyse = !!(roles.owner || roles.operator)
const stages = ['待联系','已联系','量房','报价','签约','流失']
const model = ref('first')
const stage = ref('')
const valid = ref('')
const search = ref('')
const filterPhone = ref('')
const dimension = ref('video')
const history = ref<{id:string; items:HistoryItem[]; more:boolean; page:number}>()
const assignment = ref<{id:string; target:string}>()
const statsPage = ref(1)
function displayTime(value:string) {
  return new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})
}
const page = ref(1)
const leads = ref<{as_of:string; reminders:Record<Reminder | "pending",number>; items:Lead[]; more:boolean; staff:{id:string;display_name:string}[]}>()
const summary = ref<{items:Metrics[]; more:boolean; total:Metrics; funnel:{contacts:number; valid:number; signed:number; valid_percent:string|null; signed_percent:string|null}}>()
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const blank = () => ({ name:'', phone:'', estate:'', craft:'', source:'视频', ref:'', day:today })
const contact = ref(blank())
const notice = ref('')
const error = ref('')
const busy = ref(false)
const revealed = ref<{id:string;phone:string}>()
async function showPhone(row:Lead) {
  const result = await request<{phone:string}>('/growth/leads/' + row.id + '/phone', write('POST', undefined, csrf))
  revealed.value = {id:row.id,phone:result.phone}
  setTimeout(() => { if (revealed.value?.id === row.id) revealed.value = undefined }, 15000)
}
const editor = ref<Lead>()
const time = ref('')
const money = (n?:string|null) => n == null ? '—' : '¥' + n
function open(row:Lead) {
  editor.value = {...row}
  time.value = row.next_at ? new Date(Date.parse(row.next_at) + 28800000).toISOString().slice(0,16) : ''
}
async function showHistory(id:string, page:number) {
  const result = await request<{items:HistoryItem[]; more:boolean}>('/growth/leads/' + id + '/history?page=' + page)
  history.value = {...result, id, page}
}
async function assign(row:Lead) {
  await request('/growth/leads/' + row.id + '/assignment', write('PUT', {
    revision:row.revision, assignee_id:assignment.value!.target || null,
  }, csrf))
  assignment.value = undefined
  editor.value = undefined
  notice.value = '已更新客资负责人。'
}
function filter() {
  editor.value = assignment.value = history.value = undefined
  page.value = 1
  filterPhone.value = search.value
  void run()
}
const selected = ref<string[]>([])
const confirmation = ref<{count:number; ticket:string}>()
watch(selected, () => { confirmation.value = undefined })
async function prepareExport() {
  confirmation.value = await request('/growth/leads/export/preview', write('POST', {ids:selected.value}, csrf))
}
async function exportFile() {
  const ticket = confirmation.value?.ticket
  confirmation.value = undefined
  const blob = await download('/growth/leads/export', write('POST', {ids:selected.value, ticket, confirmed:true}, csrf))
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = 'masked-leads.xlsx'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  selected.value = []
  notice.value = '已生成脱敏工作簿并记录审计。'
}
function imported() {
  reminder.value = ''
  stage.value = valid.value = search.value = ''
  filter()
}
async function loadStats(number:number) {
  const query = '&model=' + model.value + '&dimension=' + dimension.value + '&page=' + number
  summary.value = undefined
  summary.value = await request('/growth/attribution' + props.period + query)
  statsPage.value = number
}
function reportPage(number:number) {
  void run(() => loadStats(number), false)
}
async function load() {
  selected.value = []
  confirmation.value = undefined
  if (analyse) await loadStats(statsPage.value)
  if (edit) {
    const query = new URLSearchParams({compact:'true'})
    if (reminder.value) query.set('reminder',reminder.value)
    if (stage.value) query.set('stage', stage.value)
    if (valid.value) query.set('valid', valid.value)
    leads.value = filterPhone.value
      ? await request('/growth/leads/search?' + query, write('POST', {phone:filterPhone.value}, csrf))
      : await request('/growth/leads?' + query + '&page=' + page.value)
  }
}
let queued = false
async function run(action?:()=>Promise<void>, reload=true) {
  if (busy.value) { queued = true; return }
  busy.value = true
  revealed.value = undefined
  notice.value = error.value = ''
  try {
    if (action) await action()
    if (reload) await load()
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally {
    busy.value = false
    if (queued) { queued = false; void run() }
  }
}
async function capture() {
  const {ref:link, ...body} = contact.value
  const key = link.startsWith('p:') ? 'campaign_id' : 'video_id'
  const result = await request<{merged:boolean}>('/growth/leads', write('POST', {...body, [key]:link.slice(2)}, csrf))
  notice.value = result.merged ? '相同手机号已合并，保留原资料和新来源。' : '已登记客资。'
  contact.value = blank()
  reminder.value = ''
  stage.value = valid.value = search.value = filterPhone.value = ''
  page.value = 1
  editor.value = undefined
}
async function save() {
  const l = editor.value!
  const deal = l.stage === '签约' ? {amount:l.amount, designer:l.designer, signed_on:l.signed_on} : {}
  await request('/growth/leads/' + l.id, write('PUT', {
    stage:l.stage, revision:l.revision, staff:l.staff, valid:l.stage === '签约' || (l.stage !== '待联系' && l.valid),
    next_at:time.value && !['签约','流失'].includes(l.stage) ? time.value + ':00+08:00' : null, ...deal,
  }, csrf))
  history.value = undefined
  reportRevision.value++
  notice.value = '已保存跟进记录。'
  editor.value = undefined
}
watch(() => [props.plans, props.videos], () => {
  const link = contact.value.ref
  const key = link.slice(2)
  if (link && !(link.startsWith('p:') ? props.plans.some(p => p.id===key) : props.videos.has(key))) {
    contact.value.ref = ''
  }
})
watch(() => props.generation, () => { statsPage.value=1; void run() }, {immediate:true})
</script>

<template>
  <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
  <p v-if="notice" class="inline-message success" role="status">{{ notice }}</p>
  <BusinessReport v-if="analyse" :session="session" :period="period" :generation="generation" :revision="reportRevision" :model="model" @session-expired="emit('sessionExpired')" />
  <section v-if="analyse" class="directory-surface dashboard-panel">
    <h2>投放归因</h2>
    <div class="growth-form">
    <label>归因维度<select v-model="dimension" @change="reportPage(1)" :disabled="busy">
      <option value="video">成片</option><option value="ip">IP</option><option value="account">账号</option><option value="campaign">计划</option>
    </select></label>
    <label>归因方式
      <select v-model="model" @change="reportPage(1)" :disabled="busy">
        <option value="first">首触</option><option value="last">末触</option>
      </select>
    </label>
    </div>
    <p class="page-description">按统计截止日已登记的来源归因，线索按接触日、签约按成交日统计。有效线索须已接通且有意向。</p>
    <template v-if="summary">
      <dl class="dashboard-totals">
        <div><dt>有效 / 去重线索</dt><dd>{{ summary.total.valid }} / {{ summary.total.count }}</dd></div>
        <div><dt>有效线索成本</dt><dd>{{ money(summary.total.lead_cost) }}</dd></div>
        <div><dt>签约单数</dt><dd>{{ summary.total.deals }}</dd></div>
        <div v-if="roles.owner"><dt>真实获客成本</dt><dd>{{ money(summary.total.acquisition_cost) }}</dd></div>
      </dl>
      <h3>转化漏斗</h3>
      <p class="page-description">仅跟踪所选触点在周期内的客户，按当前有效状态核对。跨期客资签约计入上方签约单数。</p>
      <ol class="conversion">
        <li>去重接触 <strong>{{ summary.funnel.contacts }}</strong></li>
        <li>有效 <strong>{{ summary.funnel.valid }}</strong> · 接触转有效 {{ summary.funnel.valid_percent ? summary.funnel.valid_percent+'%' : '—' }}</li>
        <li>同期签约 <strong>{{ summary.funnel.signed }}</strong> · 有效转签约 {{ summary.funnel.signed_percent ? summary.funnel.signed_percent+'%' : '—' }}</li>
      </ol>
      <article v-for="r in summary.items" :key="r.video_id || r.account_id || r.ip_id || r.campaign_id || 'unbound'">
        <strong>{{ r.label }}</strong>
        <p>消耗 {{ money(r.cost) }}　有效 {{ r.valid }} / {{ r.count }}　有效线索成本 {{ money(r.lead_cost) }}　签约 {{ r.deals }}<span v-if="roles.owner">　真实获客成本 {{ money(r.acquisition_cost) }}</span></p>
      </article>
      <nav v-if="statsPage>1 || summary.more" aria-label="归因翻页">
        <button class="button secondary" :disabled="busy || statsPage===1" @click="reportPage(statsPage-1)">上一页</button>
        第 {{ statsPage }} 页
        <button class="button secondary" :disabled="busy || !summary.more" @click="reportPage(statsPage+1)">下一页</button>
      </nav>
    </template>
  </section>
  <section v-if="edit" class="directory-surface dashboard-panel">
    <h2>登记客资</h2>
    <p class="page-description">仅填写模拟资料。相同手机号会追加来源，保留原跟进信息。</p>
    <form class="growth-form" @submit.prevent="run(capture)">
      <label>客户姓名<input v-model.trim="contact.name" required maxlength="60"></label>
      <label>模拟手机号<input type="tel" required pattern="1[3-9][0-9]{9}" maxlength="11" v-model="contact.phone"></label>
      <label>意向楼盘<input v-model="contact.estate" maxlength="120"></label>
      <label>意向工艺<input v-model="contact.craft" maxlength="120"></label>
      <label>来源类型<select v-model="contact.source"><option v-for="s in ['视频','私信','表单','直播']" :key="s">{{ s }}</option></select></label>
      <label>来源关联<select v-model="contact.ref" required>
        <option value="">请选择成片或计划</option>
        <optgroup label="投放计划"><option v-for="p in plans" :key="p.id" :value="'p:'+p.id">{{ p.name }}</option></optgroup>
        <optgroup label="成片"><option v-for="[id,label] in videos" :key="id" :value="'v:'+id">{{ label }}</option></optgroup>
      </select></label>
      <label>接触日期<input v-model="contact.day" type="date" required></label>
      <button class="button primary" :disabled="busy">登记客资</button>
    </form>
    <LeadImport :csrf="csrf" @imported="imported" @session-expired="emit('sessionExpired')" />
    <h2>跟进台账</h2>
    <p class="page-description">按北京时间核对全部待办，签约与流失不提醒。数量跟随客资筛选，与投放周期无关。</p>
    <div v-if="leads" class="reminders" role="group" aria-label="跟进提醒">
      <button v-for="(label,key) in reminderLabels" :key="key" :class="{late:key==='overdue' && leads.reminders[key]}"
        :disabled="busy" :aria-pressed="reminder===key" @click="reminder=reminder===key?'':key;filter()">
        {{ label }} <strong>{{ leads.reminders[key] }}</strong>
      </button>
    </div>
    <p v-if="leads?.reminders.pending" role="alert">还有 {{ leads.reminders.pending }} 条历史客资待重建提醒索引，请联系运维核对。</p>
    <p v-if="leads" class="page-description">截至 {{ displayTime(leads.as_of) }} · {{ reminder ? '已筛选「'+reminderLabels[reminder]+'」，再次点击可取消' : '显示全部阶段的匹配结果' }}
      <button class="button subtle" :disabled="busy" @click="filter">刷新提醒</button>
    </p>
    <form class="growth-form" @submit.prevent="filter">
      <label>手机号精确查找<input v-model.trim="search" type="tel" maxlength="11" autocomplete="off" pattern="1[3-9][0-9]{9}" placeholder="完整手机号"></label>
      <label>阶段筛选<select v-model="stage" :disabled="busy"><option value="">全部阶段</option>
        <option v-for="s in stages" :key="s">{{ s }}</option></select></label>
      <label>有效性<select v-model="valid" :disabled="busy"><option value="">全部</option>
        <option value="true">有效</option><option value="false">未认定有效</option></select></label>
      <button class="button primary" :disabled="busy">查找客资</button>
      <button type="button" class="button secondary" :disabled="busy" @click="reminder='';stage=valid=search='';filter()">清空筛选</button>
    </form>
    <p v-if="!leads?.items.length">没有匹配的客资。</p>
    <div v-if="roles.operator && leads?.items.length">
      <button class="button secondary" :disabled="busy || !selected.length" @click="run(prepareExport,false)">导出本页所选（{{ selected.length }}）</button>
      <div v-if="confirmation" role="group" aria-label="导出确认">
        <p>即将下载 {{ confirmation.count }} 条客资，仅含脱敏手机号、阶段和有效性。此次导出将留痕，请在 5 分钟内确认。</p>
        <button class="button primary" :disabled="busy" @click="run(exportFile,false)">确认脱敏导出</button>
        <button class="button secondary" :disabled="busy" @click="confirmation=undefined">取消导出</button>
      </div>
    </div>
    <article v-for="l in leads?.items" :key="l.id">
      <label v-if="roles.operator" class="export-pick"><input type="checkbox" :value="l.id" v-model="selected" :disabled="busy"> 选入导出</label>
      <strong>{{ l.name }} · {{ revealed?.id === l.id ? revealed.phone : l.phone }} · {{ l.stage }}</strong>
      <button v-if="revealed?.id !== l.id" class="button subtle" :disabled="busy" @click="run(() => showPhone(l),false)">查看号码（留痕）</button>
      <button v-else class="button subtle" @click="revealed=undefined">隐藏</button>
      <p>{{ l.estate }}　{{ l.craft }}　跟进人 {{ l.staff || '待分配' }}
        <strong v-if="l.reminder" :class="{late:l.reminder==='overdue'}">{{ reminderLabels[l.reminder] }} {{ l.next_at ? displayTime(l.next_at) : '' }}</strong>
      </p>
      <template v-if="roles.operator">
        <p>负责人 {{ leads?.staff.find(s => s.id === l.assignee_id)?.display_name || (l.assignee_id ? '账号不可用' : '待分配') }}</p>
        <button class="button subtle" @click="assignment={id:l.id,target:l.assignee_id || ''}">分配负责人</button>
        <form v-if="assignment?.id===l.id" class="growth-form" @submit.prevent="run(() => assign(l))">
          <label>客资账号<select v-model="assignment.target">
            <option value="">取消分配</option>
            <option v-for="s in leads?.staff" :key="s.id" :value="s.id">{{ s.display_name }} · {{ s.id.slice(0,8) }}</option>
          </select></label>
          <button class="button primary" :disabled="busy">确认分配</button>
          <button type="button" class="button secondary" @click="assignment=undefined">取消</button>
        </form>
      </template>
      <LeadTouches :id="l.id" :key="l.id + l.revision" :count="l.touch_count" @session-expired="emit('sessionExpired')" />
      <p v-if="l.signed_on && roles.operator">客资编号 {{ l.id }}</p>
      <p v-if="l.signed_on">签约 {{ l.signed_on }} · {{ money(l.amount) }} · 设计师 {{ l.designer }}</p>
      <button class="button secondary" :disabled="busy" @click="history?.id===l.id ? history=undefined : run(() => showHistory(l.id,1),false)">
        {{ history?.id===l.id ? '收起历史' : '跟进历史' }}
      </button>
      <div v-if="history && history.id===l.id">
        <p v-if="!history.items.length">暂无历史快照，旧记录未补录。</p>
        <p v-for="entry in history.items" :key="entry.revision">
          {{ displayTime(entry.created_at) }} · {{ entry.staff }} · {{ entry.stage }} · {{ entry.valid ? '有效' : '未认定有效' }}
          <span v-if="entry.next_at"> · 下次 {{ displayTime(entry.next_at) }}</span>
          <span v-if="entry.signed_on"> · {{ entry.signed_on }} 签约 {{ money(entry.amount) }} · {{ entry.designer }}</span>
        </p>
        <button v-if="history.page>1" class="button subtle" :disabled="busy" @click="run(() => showHistory(l.id,history!.page-1),false)">较新记录</button>
        <button v-if="history.more" class="button subtle" :disabled="busy" @click="run(() => showHistory(l.id,history!.page+1),false)">更早记录</button>
      </div>
      <button class="button secondary" @click="open(l)">记录跟进</button>
      <form v-if="editor && editor.id === l.id" class="growth-form" @submit.prevent="run(save)">
        <label>跟进人<input v-model="editor.staff" required maxlength="60"></label>
        <label>跟进阶段<select v-model="editor.stage"><option v-for="s in stages" :key="s">{{ s }}</option></select></label>
        <label v-if="!['待联系','签约'].includes(editor.stage)"><span><input style="width:auto" type="checkbox" v-model="editor.valid"> 已接通且有意向</span></label>
        <label v-if="!['签约','流失'].includes(editor.stage)">下次跟进（北京）<input type="datetime-local" v-model="time"></label>
        <template v-if="editor.stage === '签约'">
          <label>签约日期<input type="date" v-model="editor.signed_on" required></label>
          <label>成交金额（元）<input type="number" min="0.01" step="0.01" v-model="editor.amount" required></label>
          <label>设计师<input v-model="editor.designer" required maxlength="60"></label>
        </template>
        <button class="button primary" :disabled="busy">保存跟进</button>
        <button class="button secondary" type="button" @click="editor=undefined">取消</button>
      </form>
    </article>
    <button class="button secondary" :disabled="busy || page===1" @click="page--;history=editor=assignment=undefined;run()">上一页</button>
    第 {{ page }} 页
    <button class="button secondary" :disabled="busy || !leads?.more" @click="page++;history=editor=assignment=undefined;run()">下一页</button>
  </section>
</template>

<style scoped>
.reminders {display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:10px;margin:14px 0}
.reminders button {display:flex;align-items:center;justify-content:space-between;background:#f2f6f9;padding:12px;border:1px solid #dbe4ed;border-radius:6px;color:#2c465c;font-size:14px;min-height:48px}
.reminders button strong {font-size:20px}.reminders .late,.late {color:#914112;background:#fff4e5}
.reminders button[aria-pressed=true] {border-color:#365973;box-shadow:inset 0 0 0 1px #365973}
.conversion {display:flex; flex-wrap:wrap; gap:8px; padding:0; list-style:none}
.conversion li {flex:1 1 180px; padding:12px; border-left:3px solid #577995; background:#edf4f8; font-size:14px}
.export-pick {display:inline-flex; align-items:center; min-height:44px; gap:6px; margin-right:10px}
</style>
