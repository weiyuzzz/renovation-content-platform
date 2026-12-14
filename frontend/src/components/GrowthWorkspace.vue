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
const start = ref(date.slice(0, 8) + '01')
const end = ref(date)
const limit = ref('')
const busy = ref(false)
const error = ref('')
const message = ref('')
const statuses = { active:'正常', paused:'暂停', ended:'结束' }
const editor = ref<Plan>()
const money = (value: string | null) => value == null ? '—' : '¥' + value
type Stats = { cost:string; forms:number; form_cost:string|null; impressions:number; clicks:number }
type Video = { ip_name:string; ip_id:string; script_id:string; version_no:number; id:string; title:string; request_id:string|null; handle:string; platform_account_id:string }
type Plan = Stats & { status:keyof typeof statuses; revision:number; can_edit:boolean; id:string; name:string; platform:string; video_id:string; budget:string; area:string; starts:string; ends:string }
type Report = { trend:Point[]; form_limit:string|null; videos:Video[]; plans:Plan[]; total?:Stats; daily:(Stats & { day:string; account_id:string })[] }
const data = ref<Report>()
const plan = ref({ name:'', area:'', budget:'', platform:'抖音本地推', video_id:'', starts:date, ends:date })
const pending = computed(() => data.value?.videos.filter(v => v.request_id && !data.value?.plans.some(p => p.video_id === v.id)) ?? [])
const videoLabel = (v:Video) => v.ip_name + ' · ' + v.handle + ' · ' + v.title + ' V' + v.version_no + ' · ' + v.id.slice(0,8)
const videos = computed(() => new Map(data.value?.videos.map(v => [v.id, videoLabel(v)])))
const accounts = computed(() => new Map(data.value?.videos.map(v => [v.platform_account_id, v.handle])))
const ips = computed(() => new Map(data.value?.videos.map(v => [v.ip_id, v.ip_name])))
const scripts = computed(() => new Map(data.value?.videos.map(v => [v.id, v.script_id])))
const generation = ref(0)
const period = ref('')
const applied = ref('')
async function refresh() {
  const query = '?start=' + start.value + '&end=' + end.value
  const label = start.value + ' 至 ' + end.value
  const threshold = limit.value ? '&form_limit=' + encodeURIComponent(limit.value) : ''
  data.value = await request<Report>('/growth/campaigns' + query + threshold)
  period.value = label
  applied.value = query
  generation.value++
}
async function run(action?: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = message.value = ''
  try {
    if (action) await action()
    await refresh()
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
    <header><h1>投放与客资</h1><p class="page-description">二期演练 · 仅使用模拟数据，不连接广告平台</p></header>
    <form class="directory-surface growth-form" @submit.prevent="run()">
      <label>统计开始<input type="date" v-model="start" required></label>
      <label>统计结束<input type="date" v-model="end" :min="start" required></label>
      <label v-if="roles.operator || roles.owner || roles.advertiser">表单成本上限（元）<input v-model="limit" type="number" step="0.01" min="0.01" placeholder="选填，仅试算"></label>
      <button class="button primary" :disabled="busy">查询</button>
    </form>
    <p v-if="message" class="inline-message success" role="status">{{ message }}</p>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <template v-if="data">
      <section v-if="data.total" class="directory-surface dashboard-panel">
        <h2>投放概览</h2><p class="page-description">{{ period }}</p>
        <dl class="dashboard-totals">
          <div><dt>消耗</dt><dd>{{ money(data.total.cost) }}</dd></div>
          <div><dt>表单</dt><dd>{{ data.total.forms }}</dd></div>
          <div><dt>表单成本</dt><dd>{{ money(data.total.form_cost) }}</dd></div>
        </dl>
        <SpendTrend :points="data.trend" :limit="data.form_limit" />
      </section>
      <LeadWorkspace v-if="roles.operator || roles.owner || roles.lead_staff" :session="session" :period="applied" :generation="generation" :videos="videos" :accounts="accounts" :ips="ips" :scripts="scripts" :plans="data.plans" @session-expired="emit('sessionExpired')" />
      <section v-if="canPlan" class="directory-surface dashboard-panel">
        <h2>待填写计划 · {{ pending.length }}</h2>
        <p v-if="!data.videos.length">请先到排期日历登记成片。</p>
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
        :can-plan="canPlan" :csrf="csrf" @session-expired="emit('sessionExpired')" @imported="run()" />
      <section v-if="data.total" class="directory-surface dashboard-panel">
        <h2>投放台账</h2>
        <p v-if="!data.plans.length">还没有投放计划。</p>
        <article v-for="p in data.plans" :key="p.id">
          <strong>{{ p.name }} · {{ p.platform }} · {{ p.area }} · {{ statuses[p.status] }}</strong>
          <p>{{ videos.get(p.video_id) }} · {{ p.starts }} 至 {{ p.ends }}</p>
          <p>预算 {{ money(p.budget) }}　周期消耗 {{ money(p.cost) }}　曝光 {{ p.impressions }}　点击 {{ p.clicks }}　表单 {{ p.forms }}　表单成本 {{ money(p.form_cost) }}</p>
          <a v-if="roles.owner || roles.operator" :href="'/scripts/' + scripts.get(p.video_id)">查看关联脚本</a>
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
          {{ r.day }} · {{ accounts.get(r.account_id) }} · 消耗 {{ money(r.cost) }} · {{ r.forms }} 张表单 · 每张 {{ money(r.form_cost) }}
        </article>
        <p v-if="!data.daily.length">统计周期内没有消耗记录。</p>
      </section>
    </template>
  </section>
</template>

<style>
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
.growth .dashboard-panel {min-width:0}
@media (max-width:640px) {
  .growth :is(.button, select, input:not([type=checkbox])) {min-height:44px}
  .growth .growth-form label {flex-basis:100%}
}
</style>
