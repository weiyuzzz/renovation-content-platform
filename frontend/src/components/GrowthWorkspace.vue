<script setup lang="ts">
import SpendTrend, { type Point } from "./SpendTrend.vue"
import SpendLedger from "./SpendLedger.vue"
import LeadWorkspace from "./LeadWorkspace.vue"
import { computed, ref, onMounted } from 'vue'
import { request, write, errorMessage, ApiError, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const roles = props.session.user.roles
const canPlan = !!(roles.operator || roles.advertiser)
const csrf = props.session.csrf_token
const date = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const params = new URLSearchParams(location.search)
function initialDate(key: string, fallback: string) {
  const value = params.get(key)
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) ? value : fallback
}
const start = ref(initialDate('start', date.slice(0, 8) + '01'))
const end = ref(initialDate('end', date))
const limit = ref('')
const busy = ref(false)
const error = ref('')
const message = ref('')
const statuses = { active:'正常', paused:'暂停', ended:'结束' }
const editor = ref<Plan>()
const money = (value: string | null) => value == null ? '—' : '¥' + value
type Stats = { cost:string; forms:number; form_cost:string|null; impressions:number; clicks:number }
type Video = { planned:boolean; ip_name:string; ip_id:string; script_id:string; version_no:number; id:string; title:string; request_id:string|null; handle:string; platform_account_id:string }
type Plan = Stats & { lifetime_cost:string; remaining:string; budget_alert:boolean; status:keyof typeof statuses; revision:number; can_edit:boolean; id:string; name:string; platform:string; video_id:string; budget:string; area:string; starts:string; ends:string }
type Report = { budget_pct?:number; budget_alerts?:number; plan_page:number; video_page:number; plan_more:boolean; video_more:boolean; linked_videos?:Video[]; trend:Point[]; form_limit:string|null; videos:Video[]; plans:Plan[]; total?:Stats; daily:(Stats & { day:string; account_id:string; handle:string })[] }
const data = ref<Report>()
const plan = ref({ name:'', area:'', budget:'', platform:'抖音本地推', video_id:'', starts:date, ends:date })
const pending = computed(() => data.value?.videos.filter(v => v.request_id && !v.planned) ?? [])
const videoLabel = (v:Video) => v.ip_name + ' · ' + v.handle + ' · ' + v.title + ' V' + v.version_no + ' · ' + v.id.slice(0,8)
const videos = computed(() => new Map(data.value?.videos.map(v => [v.id, videoLabel(v)])))
const parents = computed(() => new Map([...(data.value?.videos ?? []), ...(data.value?.linked_videos ?? [])].map(v => [v.id, v])))
const filters = ref({plan_q:'', video_q:'', pending:false, budget_pct:100, alerts_only:false})
const activeFilters = ref({...filters.value})
const generation = ref(0)
const period = ref('')
const applied = ref('')
async function refresh(directory = false, planPage=1, videoPage=1) {
  const query = '?start=' + start.value + '&end=' + end.value
  const label = start.value + ' 至 ' + end.value
  const threshold = limit.value ? '&form_limit=' + encodeURIComponent(limit.value) : ''
  const search = directory ? activeFilters.value : filters.value
  const params = new URLSearchParams({plan_q:search.plan_q, video_q:search.video_q, pending:String(search.pending),
    budget_pct:String(search.budget_pct), alerts_only:String(search.alerts_only), plan_page:String(planPage), video_page:String(videoPage)})
  const dateQuery = directory ? applied.value : query
  const costQuery = directory ? (data.value?.form_limit ? '&form_limit=' + data.value.form_limit : '') : threshold
  const result = await request<Report>('/growth/campaigns' + dateQuery + costQuery + '&' + params)
  data.value = result
  if (!result.videos.some(v => v.id === plan.value.video_id)) plan.value.video_id = ''
  if (!result.plans.some(p => p.id === editor.value?.id)) editor.value = undefined
  if (directory) return
  activeFilters.value = {...search}
  period.value = label
  applied.value = query
  generation.value++
}
async function run(action?: () => Promise<void>, pages?:[number,number]) {
  if (busy.value) return
  busy.value = true
  error.value = message.value = ''
  try {
    if (action) await action()
    if (pages) await refresh(true, ...pages)
    else await refresh()
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { busy.value = false }
}
async function createPlan() {
  await request('/growth/campaigns', write('POST', plan.value, csrf))
  message.value = '已保存计划，未发起实际投放。'
  plan.value.name = ''
}
async function editPlan() {
  const {id, revision, area, budget, status, starts, ends} = editor.value!
  await request('/growth/campaigns/' + id, write('PUT', {
    area, budget, status, starts, ends, expected_revision:revision,
  }, csrf))
  message.value = '已更新内部计划，未操作广告平台。'
  editor.value = undefined
}
onMounted(() => run())
</script>

<template>
  <section class="content-area growth">
    <header><h1>投放与客资</h1><p class="page-description">V3.0 Alpha 1 · 独立演练，预警仅在站内显示，不操作广告平台</p></header>
    <form class="directory-surface growth-form" @submit.prevent="run()">
      <label>统计开始<input type="date" v-model="start" required></label>
      <label>统计结束<input type="date" v-model="end" :min="start" required></label>
      <label v-if="roles.operator || roles.owner || roles.advertiser">表单成本上限（元）<input v-model="limit" type="number" step="0.01" min="0.01" placeholder="选填，仅试算"></label>
      <template v-if="roles.operator || roles.owner || roles.advertiser">
        <label>预算提醒线（%）<input type="number" required min="1" max="100" step="1" v-model="filters.budget_pct" :disabled="busy"></label>
        <label><span><input type="checkbox" style="width:auto" v-model="filters.alerts_only" :disabled="busy"> 仅看预算预警计划</span></label>
      </template>
      <label>计划目录<input type="search" v-model.trim="filters.plan_q" maxlength="120" :disabled="busy" placeholder="按计划名称查找"></label>
      <label>成片目录<input type="search" v-model.trim="filters.video_q" maxlength="120" :disabled="busy" placeholder="标题、账号、IP 或编号"></label>
      <label v-if="canPlan"><span><input style="width:auto" type="checkbox" v-model="filters.pending" :disabled="busy"> 仅待填计划成片</span></label>
      <button class="button primary" :disabled="busy">查询</button>
    </form>
    <p v-if="message" class="inline-message success" role="status">{{ message }}</p>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <template v-if="data">
      <section class="directory-surface dashboard-panel">
        <p class="page-description">目录筛选和翻页仅改变台账与下拉选项。统计仍覆盖周期内全部可见数据。</p>
        <nav class="directory-pages" aria-label="投放目录翻页">
          <div>计划第 {{ data.plan_page }} 页 · {{ data.plans.length }} 条
            <button class="button secondary" :disabled="busy || data.plan_page===1" @click="run(undefined,[data.plan_page-1,data.video_page])">上页计划</button>
            <button class="button secondary" :disabled="busy || !data.plan_more" @click="run(undefined,[data.plan_page+1,data.video_page])">下页计划</button>
          </div>
          <div>成片第 {{ data.video_page }} 页 · {{ data.videos.length }} 条
            <button class="button secondary" :disabled="busy || data.video_page===1" @click="run(undefined,[data.plan_page,data.video_page-1])">上页成片</button>
            <button class="button secondary" :disabled="busy || !data.video_more" @click="run(undefined,[data.plan_page,data.video_page+1])">下页成片</button>
          </div>
        </nav>
      </section>
      <section v-if="data.total" class="directory-surface dashboard-panel">
        <h2>投放概览</h2><p class="page-description">{{ period }}</p>
        <dl class="dashboard-totals">
          <div><dt>消耗</dt><dd>{{ money(data.total.cost) }}</dd></div>
          <div><dt>表单</dt><dd>{{ data.total.forms }}</dd></div>
          <div><dt>表单成本</dt><dd>{{ money(data.total.form_cost) }}</dd></div>
        </dl>
        <p :class="['budget-note', {alert:data.budget_alerts}]">
          <strong>预算预警 · {{ data.budget_alerts }} 个计划</strong>
          全部可见计划中，累计消耗达到预算的 {{ data.budget_pct }}% 或以上。按计划全周期计算，可在上方筛选。
        </p>
        <SpendTrend :points="data.trend" :limit="data.form_limit" />
      </section>
      <LeadWorkspace v-if="roles.operator || roles.owner || roles.lead_staff" :session="session" :period="applied" :generation="generation" :videos="videos" :plans="data.plans" @session-expired="emit('sessionExpired')" />
      <section v-if="canPlan" class="directory-surface dashboard-panel">
        <h2>本页待填写计划 · {{ pending.length }}</h2>
        <p v-if="!data.videos.length">当前目录没有成片，请调整筛选或到排期日历登记成片。</p>
        <button v-for="v in pending" :key="v.id" class="button secondary" @click="plan.video_id = v.id">{{ videoLabel(v) }}</button>
        <form v-if="data.videos.length" class="growth-form" @submit.prevent="run(createPlan)">
          <label>绑定成片<select v-model="plan.video_id" required><option value="">请选择成片</option>
            <option v-for="v in data.videos" :key="v.id" :value="v.id">{{ videoLabel(v) }}</option></select></label>
          <label>平台<select v-model="plan.platform"><option>抖音本地推</option><option>千川</option></select></label>
          <label>计划名<input v-model.trim="plan.name" required maxlength="120"></label>
          <label>区域<input v-model.trim="plan.area" required maxlength="100"></label>
          <label>预算（元）<input v-model="plan.budget" type="number" min="0.01" step="0.01" required></label>
          <label>计划开始<input v-model="plan.starts" type="date" required></label>
          <label>计划结束<input v-model="plan.ends" type="date" :min="plan.starts" required></label>
          <button class="button primary" :disabled="busy">保存计划</button>
        </form>
      </section>
      <SpendLedger v-if="data.total" :period="applied" :generation="generation" :plans="data.plans"
        :can-plan="canPlan" :operator="!!roles.operator" :csrf="csrf" @session-expired="emit('sessionExpired')" @imported="run()" />
      <section v-if="data.total" class="directory-surface dashboard-panel">
        <h2>投放台账</h2>
        <p v-if="!data.plans.length">当前目录没有匹配的计划。</p>
        <article v-for="p in data.plans" :key="p.id">
          <strong>{{ p.name }} · {{ p.platform }} · {{ p.area }} · {{ statuses[p.status] }}</strong>
          <p>{{ videoLabel(parents.get(p.video_id)!) }} · {{ p.starts }} 至 {{ p.ends }}</p>
          <p>预算 {{ money(p.budget) }}　周期消耗 {{ money(p.cost) }}　曝光 {{ p.impressions }}　点击 {{ p.clicks }}　表单 {{ p.forms }}　表单成本 {{ money(p.form_cost) }}</p>
          <p :class="['budget-note',{alert:p.budget_alert}]">
            <strong>{{ p.budget_alert ? '达到预算提醒线' : '未达提醒线' }}</strong>
            累计消耗 {{ money(p.lifetime_cost) }} · {{ p.remaining.startsWith('-') ? '超预算 '+money(p.remaining.slice(1)) : '剩余 '+money(p.remaining) }}
          </p>
          <a v-if="roles.owner || roles.operator" :href="'/scripts/' + parents.get(p.video_id)?.script_id">查看关联脚本</a>
          <button v-if="p.can_edit" class="button secondary" :disabled="busy" @click="editor={...p}">编辑计划</button>
          <form v-if="editor && editor.id===p.id" class="growth-form" @submit.prevent="run(editPlan)">
            <label>调整区域<input v-model.trim="editor.area" required maxlength="100"></label>
            <label>调整预算（元）<input v-model="editor.budget" type="number" min="0.01" step="0.01" required></label>
            <label>调整开始日期<input v-model="editor.starts" type="date" required></label>
            <label>调整结束日期<input v-model="editor.ends" type="date" :min="editor.starts" required></label>
            <label>台账状态<select v-model="editor.status">
              <option v-for="(label,key) in statuses" :key="key" :value="key">{{ label }}</option>
            </select></label>
            <button class="button primary" :disabled="busy">保存调整</button>
            <button class="button secondary" type="button" :disabled="busy" @click="editor=undefined">取消</button>
          </form>
        </article>
        <h2>账号每日加权成本</h2>
        <article v-for="r in data.daily" :key="r.day + r.account_id">
          {{ r.day }} · {{ r.handle }} · 消耗 {{ money(r.cost) }} · {{ r.forms }} 张表单 · 每张 {{ money(r.form_cost) }}
        </article>
        <p v-if="!data.daily.length">统计周期内没有消耗记录。</p>
      </section>
    </template>
  </section>
</template>

<style>
.directory-pages, .directory-pages div {display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:14px}
.directory-pages {justify-content:space-between; margin-top:12px}
.growth {display:grid; gap:16px; overflow-wrap:anywhere; grid-template-columns:minmax(0,1fr)}
.growth-form {display:flex; align-items:end; gap:12px; flex-wrap:wrap; padding:16px 0}
.growth-form.directory-surface {padding:16px}
.growth-form label {display:grid; gap:6px; font-size:14px; flex:1 1 170px; min-width:0}
.growth-form :is(input,select) {width:100%; min-width:0; padding:8px; border:1px solid #ccd5de; background:white; border-radius:6px; font:inherit}
.growth article {padding:14px 0; border-top:1px solid #dfe6eb; font-size:14px; line-height:1.7}
.growth article p {margin:4px 0}
.growth h2 {margin:8px 0 12px}
.growth .button {max-width:100%; white-space:normal; height:auto}
.growth summary {cursor:pointer; padding:8px 0}
.growth :is(button, a, summary, input, select):focus-visible {outline: 2px solid #335e8a; outline-offset: 2px}
.growth .budget-note {font-size:14px;line-height:1.8;padding:10px 12px;background:#f1f5f8;margin:10px 0}
.growth .budget-note strong {margin-right:10px}
.growth .budget-note.alert {background:#fff3df;color:#854611;border-left:3px solid #c57823}
.growth .dashboard-panel {min-width:0}
@media (max-width:640px) {
  .growth :is(.button, select, input:not([type=checkbox])) {min-height:44px}
  .growth .growth-form label {flex-basis:100%}
}
</style>
