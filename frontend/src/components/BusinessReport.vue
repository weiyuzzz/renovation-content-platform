<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ApiError, download, errorMessage, request, write, type Session } from '../api/workspace'

const props = defineProps<{ session:Session; period:string; model:string; generation:number; revision:number }>()
const emit = defineEmits<{ sessionExpired:[] }>()
const owner = !!props.session.user.roles.owner
type Sales = { deals:number; amount:string; average:string|null }
type Report = {
  current:Sales; previous:Sales; previous_start:string; previous_end:string; start:string; end:string
  people:(Sales & {label:string})[]
  total?:{ cost:string; forms:number; form_cost:string|null; valid:number; lead_cost:string|null; acquisition_cost:string|null }
  ips?:{ ip_id:string; label:string; deals:number; valid:number; cost:string; acquisition_cost:string|null }[]
}
type Preview = { ticket:string; ips:number; people:number; deals:number; amount:string }
const report = ref<Report>()
const confirmation = ref<Preview>()
const error = ref('')
const message = ref('')
const busy = ref(false)
const money = (value:string|null) => value == null ? '—' : '¥' + value
const params = computed(() => {
  const dates = new URLSearchParams(props.period)
  return {start:dates.get('start')!, end:dates.get('end')!, model:props.model}
})
const path = '/growth/performance'
let serial = 0
function fail(e:unknown) {
  if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
  else error.value = errorMessage(e)
}
watch([params, () => props.generation, () => props.revision], async (_, __, invalidate) => {
  const token = ++serial
  const controller = new AbortController()
  invalidate(() => controller.abort())
  confirmation.value = report.value = undefined
  busy.value = false
  message.value = error.value = ''
  try {
    const data = await request<Report>(path + '?' + new URLSearchParams(params.value), {
      signal:AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]),
    })
    if (serial === token) report.value = data
  } catch (e) {
    if (!controller.signal.aborted) fail(e)
  }
}, {immediate:true})

async function exportReport(confirm:boolean) {
  if (busy.value || !owner || !report.value) return
  const token = serial
  const ticket = confirmation.value?.ticket
  confirmation.value = undefined
  busy.value = true
  error.value = message.value = ''
  const options = write('POST', {...params.value, ...(confirm ? {ticket, confirmed:true} : {})}, props.session.csrf_token)
  options.signal = AbortSignal.timeout(30000)
  try {
    if (!confirm) {
      const result = await request<Preview>(path + '/preview', options)
      if (token === serial) confirmation.value = result
      return
    }
    const blob = await download(path + '/export', options)
    if (token !== serial) return
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = 'business-' + params.value.start + '-' + params.value.end + '-' + props.model + '.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
    message.value = '已生成经营报表并记录导出审计。'
  } catch (e) {
    if (token === serial) fail(e)
  } finally { if (token === serial) busy.value = false }
}
</script>

<template>
  <section class="directory-surface dashboard-panel performance">
    <header>
      <h2>{{ owner ? '经营驾驶舱' : '销售业绩' }}</h2>
      <button v-if="owner && report" class="button secondary" :disabled="busy" @click="exportReport(false)">导出经营报表</button>
    </header>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="message" class="inline-message success" role="status">{{ message }}</p>
    <template v-if="report">
      <p class="page-description">{{ report.start }} 至 {{ report.end }} · 对照上期 {{ report.previous_start }} 至 {{ report.previous_end }}</p>
      <div v-if="confirmation" class="confirm" role="group" aria-label="经营报表确认">
        <p>将导出{{ model === 'first' ? '首触' : '末触' }}经营概览、{{ confirmation.people }} 组负责人业绩和 {{ confirmation.ips }} 个 IP 的归因，含真实获客成本。签约 {{ confirmation.deals }} 单，金额 {{ money(confirmation.amount) }}。不含客户明细，5 分钟内有效。</p>
        <button class="button primary" :disabled="busy" @click="exportReport(true)">确认导出经营报表</button>
        <button class="button subtle" @click="confirmation=undefined">取消</button>
      </div>
      <div class="tiles">
        <div>签约金额<strong>{{ money(report.current.amount) }}</strong>上期 {{ money(report.previous.amount) }}</div>
        <div>签约单数<strong>{{ report.current.deals }}</strong>上期 {{ report.previous.deals }}</div>
        <div>平均签约额<strong>{{ money(report.current.average) }}</strong>上期 {{ money(report.previous.average) }}</div>
      </div>
      <template v-if="owner && report.total">
        <div class="tiles">
          <div>表单成本<strong>{{ money(report.total.form_cost) }}</strong>表单 {{ report.total.forms }} 张</div>
          <div>有效线索成本<strong>{{ money(report.total.lead_cost) }}</strong>有效 {{ report.total.valid }} 人</div>
          <div>真实获客成本<strong>{{ money(report.total.acquisition_cost) }}</strong>消耗 {{ money(report.total.cost) }}</div>
        </div>
        <details><summary>IP 获客表现 · {{ model === 'first' ? '首触' : '末触' }}（在下方投放归因中切换）</summary>
          <article v-for="r in report.ips" :key="r.ip_id" class="result">
            <strong>{{ r.label }}</strong><span>消耗 {{ money(r.cost) }}</span><span>有效 {{ r.valid }} 人 · 签约 {{ r.deals }} 单</span><span>获客 {{ money(r.acquisition_cost) }}</span>
          </article>
          <p v-if="!report.ips?.length">所选周期没有归因数据。</p>
        </details>
      </template>
      <h3>签约时负责人业绩</h3>
      <p class="page-description">按签约日期和签约时分配的账号试算，后续移交不改变归属。未分配与历史缺失单列。</p>
      <article v-for="(r,i) in report.people" :key="i" class="result">
        <strong>{{ r.label }}</strong><span>签约 {{ r.deals }} 单</span>
        <span>金额 {{ money(r.amount) }}</span><span>均单 {{ money(r.average) }}</span>
      </article>
      <p v-if="!report.people.length">所选周期没有签约。</p>
    </template>
    <p v-else-if="!error" role="status">正在核对业绩…</p>
  </section>
</template>

<style scoped>
.performance header {display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.tiles,.result {display:grid;gap:12px;grid-template-columns:repeat(3,minmax(0,1fr));margin:14px 0}
.tiles div {padding:14px;background:#eff4f8;color:#435b70;font-size:14px}
.tiles strong {display:block;color:#1c3d56;font-size:clamp(18px,1.8vw,25px);margin:6px 0}
.result {grid-template-columns:1.4fr .8fr 1fr 1fr;margin:0}
.performance {font-variant-numeric:tabular-nums}
.performance h3 {font-size:16px;margin:18px 0 6px}
.confirm {background:#fff5e4;color:#65451d;padding:12px 16px;line-height:1.7}
@media(max-width:760px) {
  .tiles,.result {grid-template-columns:1fr;gap:6px}
  .tiles div {display:grid;gap:4px;align-items:center;grid-template-columns:1fr 1fr}
  .tiles strong {grid-row:1/3;grid-column:2;text-align:right}
}
</style>
