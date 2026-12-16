<script setup lang="ts">
import QualityReview from './QualityReview.vue'
import { computed, nextTick, ref } from 'vue'
import { channels, fields, risks, type ScriptContent } from '../api/content'
import { ApiError, errorMessage, request, write } from '../api/workspace'

const props = defineProps<{ modelEnabled: boolean; topicId: string; csrf: string; disabled: boolean; linked: boolean }>()
const emit = defineEmits<{ sessionExpired: []; usage: [] }>()
type Preview = {
  template: number; prompt: string; model: string
  quality: { passed: number; items: { label: string; detail: string; passed: boolean }[] }
  adapter: string; cost_fen: number; usage: null | { prompt_tokens: number; completion_tokens: number }
  title: string; fields: ScriptContent; ticket: string | null; word_version: number
  current: { title: string; fields: ScriptContent; id: string } | null
  matches: { field: string; risk: keyof typeof risks; term: string }[]
}
const preview = ref<Preview>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const reason = ref('facts')
const confirmed = ref(false)
const heading = ref<HTMLElement>()
const path = '/topics/' + props.topicId + '/suggestion'
const keys = Object.keys(fields) as (keyof ScriptContent)[]
function display(value: ScriptContent[keyof ScriptContent]): string {
  if (!value) return '待补充'
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.join(' · ') || '待补充'
  return Object.entries(value).map(([key, text]) =>
    channels[key as keyof typeof channels] + ' · ' + display(text)).join('\n')
}
const rows = computed(() => {
  const data = preview.value
  if (!data) return []
  const list = keys.map(key => ({ label: fields[key], proposed: display(data.fields[key]),
    previous: data.current ? display(data.current.fields[key]) : '' }))
  if (data.current) list.unshift({ label: '脚本标题', proposed: data.title, previous: data.current.title })
  return list.filter(row => row.proposed !== row.previous)
})
function close() {
  preview.value = undefined
  confirmed.value = false
  reason.value = 'facts'
  error.value = ''
}
async function run(action: 'offline' | 'simulation' | 'accept' | 'reject') {
  if (busy.value || props.disabled) return
  busy.value = true
  error.value = ''
  try {
    notice.value = ''
    if (action === 'reject') {
      if (!preview.value?.ticket) return
      await request(path + '/reject', write('POST', {
        confirmed: true, ticket: preview.value.ticket, reason: reason.value,
      }, props.csrf))
      close()
      notice.value = '已记录不采纳原因，未创建脚本。'
      return
    }
    if (action === 'accept') {
      if (!confirmed.value || !preview.value?.ticket) return
      const result = await request<{id: string; created: boolean}>(path + '/accept',
        write('POST', { confirmed: true, ticket: preview.value.ticket }, props.csrf))
      close()
      location.assign('/scripts/' + result.id)
      return
    }
    close()
    preview.value = await request<Preview>(path + '?mode=' + action, write('POST', undefined, props.csrf))
    await nextTick()
    heading.value?.focus({ preventScroll: true })
    heading.value?.scrollIntoView({ block: "start" })
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
    if (e instanceof ApiError && [403,404,409].includes(e.status)) preview.value = undefined
  } finally {
    busy.value = false
    if (action === 'simulation' || action === 'reject') emit('usage')
  }
}
</script>

<template>
  <section class="suggestion" :aria-busy="busy">
    <div v-if="!preview" class="operations-actions">
      <button type="button" class="button secondary" :disabled="disabled || busy" @click="run('offline')">
        {{ linked ? '对比脚本建议' : '生成脚本建议' }}
      </button>
      <button v-if="modelEnabled" type="button" class="button secondary" :disabled="disabled || busy"
        @click="run('simulation')">{{ linked ? '模拟模型对比' : '模拟模型建议' }}</button>
    </div>
    <div v-else class="sheet">
      <div class="operations-heading">
        <h3 ref="heading" tabindex="-1">{{ preview.current ? '已有脚本 · 仅看差异' : '脚本建议 · 11 个字段' }}</h3>
        <button class="button subtle" :disabled="busy" @click="close">关闭预览</button>
      </div>
      <p v-if="preview.usage">本机模拟 · {{ preview.adapter }} · 输入 {{ preview.usage.prompt_tokens }} / 输出 {{ preview.usage.completion_tokens }} token · 模拟计费 {{ preview.cost_fen }} 分。请核实内容与拍摄授权。</p>
      <p v-else>离线模板 · 仅供参考。请核实现场情况和拍摄授权。</p>
      <p>模板第 {{ preview.template }} 版 · {{ preview.prompt }}<span v-if="preview.usage">（模拟方案 {{ preview.model }}）</span></p>
      <QualityReview :report="preview.quality" />
      <p v-if="preview.current">已有内容不会被覆盖。<a :href="'/scripts/' + preview.current.id">打开已有脚本</a></p>
      <div class="check" :class="{ warn: preview.matches.length }">
        通用词库第 {{ preview.word_version }} 版 · {{ preview.matches.length ? '请核对以下用词' : '未命中当前规则' }}
        <div v-for="(match,i) in preview.matches" :key="i">
          {{ risks[match.risk] }} · {{ match.term }} · {{ fields[match.field.split('.')[0] as keyof ScriptContent] || '脚本标题' }}
        </div>
      </div>
      <p v-if="!rows.length">建议与当前脚本一致。</p>
      <dl v-else>
        <div v-for="row in rows" :key="row.label" class="field">
          <dt>{{ row.label }}</dt>
          <dd v-if="preview.current"><b>当前</b>{{ row.previous }}</dd>
          <dd><b v-if="preview.current">建议</b>{{ row.proposed }}</dd>
        </div>
      </dl>
      <div v-if="preview.ticket" class="operations-actions">
        <label><input type="checkbox" v-model="confirmed"> 已核对，保存为可编辑草稿（5 分钟内有效）</label>
        <button class="button primary" :disabled="!confirmed || busy || disabled" @click="run('accept')">采纳为草稿</button>
      </div>
      <div v-if="preview.ticket && preview.usage" class="operations-actions">
        <label>不采纳原因<select v-model="reason">
          <option value="facts">事实待核实</option><option value="style">不符合人设</option><option value="risk">合规风险</option>
        </select></label>
        <button type="button" class="button secondary" :disabled="busy || disabled || confirmed" @click="run('reject')">确认不采纳</button>
      </div>
    </div>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.suggestion{grid-column:1/-1;min-width:0;overflow-wrap:anywhere}
.sheet{border:1px solid #cedde6;border-radius:8px;background:#f7fafc;padding:18px;display:grid;gap:12px}
h3,dl,dd{margin:0}
h3,.sheet{scroll-margin-top:100px}
.check{background:#e7f1f2;padding:12px;color:#245862}.warn{background:#fff1d7;color:#784415}
.field{display:grid;grid-template-columns:140px minmax(0,1fr);padding:12px 0;border-bottom:1px solid #d9e3ec;gap:6px}
dt{font-weight:600}dd{grid-column:2;white-space:pre-line;line-height:1.7}b{margin-right:10px;color:#426781}
label{display:flex;align-items:center;gap:8px;min-height:44px}input[type=checkbox]{width:18px;height:18px;flex:none}
@media(max-width:720px){.field{grid-template-columns:minmax(0,1fr)}dd{grid-column:1}.sheet{padding:12px}.button{min-height:44px}}
</style>
