<script setup lang="ts">
import SpendCorrection from "./SpendCorrection.vue"
import { ref, watch } from 'vue'
import { request, ApiError, errorMessage } from '../api/workspace'

type Stats = { cost:string; forms:number; form_cost:string|null }
type Preview = { preview_hash:string; ready:number; total:Stats; errors:{row:number; message:string}[] }
type Batch = Stats & { batch_id:string|null; rows:number; plans:number; created_at:string|null }
type Line = Stats & { revision:number; batch_id:string|null; row_no:number|null; id:string; name:string; day:string; impressions:number; clicks:number }
const props = defineProps<{ period:string; generation:number; plans:{name:string;id:string}[]; csrf:string; canPlan:boolean; operator:boolean }>()
const emit = defineEmits<{ sessionExpired:[]; imported:[] }>()
const upload = ref<HTMLInputElement>()
const preview = ref<Preview>()
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const message = ref('')
const ledgerError = ref('')
const page = ref(1)
const campaign = ref('')
const batch = ref('')
const batches = ref(false)
const rows = ref<Line[]>([])
const groups = ref<Batch[]>([])
const more = ref(false)
const money = (v:string|null) => v == null ? '—' : '¥' + v

async function submit(confirm:boolean) {
  const file = upload.value?.files?.[0]
  if (busy.value || !file) return
  busy.value = true
  error.value = message.value = ''
  const headers = { 'X-CSRF-Token': props.csrf }
  try {
    if (confirm && preview.value && !preview.value.errors.length) {
      const result = await request<{created:number; batch_id:string}>('/growth/spend', {
        method:'POST', headers:{...headers, 'X-Preview-Hash': preview.value.preview_hash}, body:file,
      })
      message.value = '已导入 ' + result.created + ' 行，批次 ' + result.batch_id + '。请按消耗日期查询。'
      upload.value!.value = ''
      preview.value = undefined
      campaign.value = ''
      selectMode(true)
      emit('imported')
    } else {
      preview.value = await request<Preview>('/growth/spend/preflight', {method:'POST', headers, body:file})
    }
  } catch (e) {
    preview.value = undefined
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { busy.value = false }
}

function corrected() {
  message.value = '已追加消耗更正，原始行已保留。'
  emit('imported')
}
function selectMode(showBatches:boolean, id='') {
  batch.value = id
  batches.value = showBatches
  page.value = 1
}
watch(() => props.plans, plans => {
  if (campaign.value && !plans.some(p => p.id === campaign.value)) {
    campaign.value = ''
    page.value = 1
  }
})
watch(() => props.generation, () => { page.value = 1 })
watch([() => props.generation, page, campaign, batch, batches], async (_, __, invalidate) => {
  const controller = new AbortController()
  invalidate(() => controller.abort())
  loading.value = true
  ledgerError.value = ''
  groups.value = []
  rows.value = []
  more.value = false
  const query = new URLSearchParams(props.period)
  query.set('page', String(page.value))
  query.set('batches', String(batches.value))
  if (campaign.value) query.set('campaign_id', campaign.value)
  if (batch.value) query.set('batch_id', batch.value)
  try {
    const result = await request<{items:Line[]|Batch[]; more:boolean}>('/growth/spend?' + query, {
      signal:AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
    })
    if (controller.signal.aborted) return
    if (batches.value) groups.value = result.items as Batch[]
    else rows.value = result.items as Line[]
    more.value = result.more
  } catch (e) {
    if (controller.signal.aborted) return
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else ledgerError.value = errorMessage(e)
  } finally { if (!controller.signal.aborted) loading.value = false }
}, {immediate:true})
</script>

<template>
  <section class="directory-surface dashboard-panel">
    <template v-if="canPlan">
      <h2>消耗导入</h2>
      <a href="/api/v1/workspace/growth/template">下载消耗模板</a>
      <form class="growth-form" @submit.prevent="submit(false)">
        <label>每日消耗（最多 2000 行，1 MB）<input ref="upload" type="file" accept=".xlsx"
          required :disabled="busy" @change="preview=undefined; error=message=''"></label>
        <button class="button secondary" :disabled="busy">预检消耗</button>
      </form>
      <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
      <p v-if="message" class="inline-message success" role="status">{{ message }}</p>
      <div v-if="preview" aria-live="polite">
        <p>可导入 {{ preview.ready }} 行 · 消耗 {{ money(preview.total.cost) }} · 表单 {{ preview.total.forms }} · 表单成本 {{ money(preview.total.form_cost) }}</p>
        <template v-if="preview.errors.length">
          <p class="inline-message error">共 {{ preview.errors.length }} 行有误，整批未写入。修正后请重新选择文件。</p>
          <ul class="issues" tabindex="0"><li v-for="e in preview.errors" :key="e.row">第 {{ e.row }} 行 · {{ e.message }}</li></ul>
        </template>
        <button v-else class="button primary" :disabled="busy" @click="submit(true)">确认导入消耗</button>
      </div>
    </template>
    <h2>消耗核对</h2>
    <p class="page-description">按上方统计周期内的消耗日期和当前可见计划汇总，含已确认的更正。跨期批次只展示符合筛选的部分。</p>
    <div class="growth-form">
      <label>核对计划<select v-model="campaign" @change="page=1">
        <option value="">全部计划</option>
        <option v-for="p in plans" :key="p.id" :value="p.id">{{ p.name }}</option>
      </select></label>
      <button class="button secondary" :aria-pressed="!batches && !batch" @click="selectMode(false)">消耗明细</button>
      <button class="button secondary" :aria-pressed="batches" @click="selectMode(true)">导入批次</button>
    </div>
    <p v-if="batch">当前批次 {{ batch }}</p>
    <p v-if="ledgerError" role="alert">{{ ledgerError }}</p>
    <p v-else-if="loading">核对中…</p>
    <p v-else-if="!rows.length && !groups.length">当前筛选下没有消耗记录。</p>
    <article v-for="b in groups" :key="b.batch_id || 'legacy'">
      <strong>{{ b.created_at ? new Date(b.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}) + '（北京）' : '历史记录 · 无批次' }}</strong>
      <p>{{ b.batch_id }} · {{ b.plans }} 个计划 · {{ b.rows }} 行</p>
      <p>消耗 {{ money(b.cost) }} · 表单 {{ b.forms }} · 表单成本 {{ money(b.form_cost) }}</p>
      <button v-if="b.batch_id" class="button secondary" @click="selectMode(false,b.batch_id)">查看批次明细</button>
    </article>
    <article v-for="r in rows" :key="r.id">
      <strong>{{ r.day }} · {{ r.name }} · {{ money(r.cost) }}</strong>
      <p>曝光 {{ r.impressions }} · 点击 {{ r.clicks }} · 表单 {{ r.forms }} · 表单成本 {{ money(r.form_cost) }}</p>
      <p class="page-description">{{ r.batch_id ? '批次 ' + r.batch_id + ' · 第 ' + r.row_no + ' 行' : '历史记录 · 无批次' }}</p>
      <SpendCorrection :row="r" :operator="operator" :csrf="csrf" :key="r.id + ':' + r.revision"
        @corrected="corrected" @session-expired="emit('sessionExpired')" />
    </article>
    <nav v-if="page>1 || more" aria-label="消耗翻页">
      <button class="button secondary" :disabled="page===1 || loading" @click="page--">上一页</button>
      第 {{ page }} 页
      <button class="button secondary" :disabled="!more || loading" @click="page++">下一页</button>
    </nav>
  </section>
</template>

<style scoped>
.issues { max-height: 15rem; overflow:auto; line-height: 1.8 }
button[aria-pressed=true] { background:#e2edf7; border-color:#526d87 }
</style>
