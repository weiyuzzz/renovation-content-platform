<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { channels, fields, risks, type Channel, type Risk, type Scan, type Script, type ScriptContent } from '../api/content'
import { chinaTime } from '../api/operations'
import { ApiError, errorMessage, request, write } from '../api/workspace'

const props = defineProps<{ script: Script; scan: Scan | null; csrf: string; busy: boolean }>()
const emit = defineEmits<{ lock: [boolean]; saved: [Script]; sessionExpired: [] }>()
type Hint = {
  original: string; before: string; after: string; count: number; reason: string; advice: string
  example: string; category_name: string; risk: Risk; platform_scope: string; word_version: number
}
type Entry = { template?: number; adapter?: string; created_at: string; action: string; field?: string; revision?: number; remaining?: number; outcome: string }
const base = computed(() => '/scripts/' + props.script.id + '/rewrite/')
const hint = ref<Hint>()
const selected = ref(0)
const occurrence = ref(0)
const replacement = ref('')
const confirmed = ref(false)
const feedback = ref('')
const history = ref<Entry[]>([])
const opened = ref(false)
const historyError = ref('')
const riskAction = { high: '修改后方可提交', medium: '修改或填写说明', low: '请人工核对' }
function name(path: string) {
  const [key, second, third] = path.split('.')
  const title = key === 'title' ? '脚本标题' : fields[key as keyof ScriptContent]
  const channel = channels[second as Channel]
  const index = channel ? third : second
  return [title, channel, index ? '第 ' + index + ' 项' : ''].filter(Boolean).join(' · ')
}
function clear() {
  hint.value = undefined
  confirmed.value = false
  replacement.value = feedback.value = ''
}
watch(() => props.scan?.id, clear)
watch(replacement, () => { confirmed.value = false })
watch(() => props.script.revision, () => { if (opened.value) loadHistory() })
function message(e: unknown) {
  if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
  return errorMessage(e)
}
async function loadHistory() {
  historyError.value = ''
  try {
    history.value = (await request<{items: Entry[]}>(base.value + 'history')).items
  } catch (e) { historyError.value = message(e) }
}
async function change(index: number, position: number, save = false) {
  if (props.busy || !props.scan || (save && !confirmed.value)) return
  emit('lock', true)
  feedback.value = ''
  const body = { check_id: props.scan.id, index, occurrence: position, expected_revision: props.script.revision }
  try {
    if (save) {
      const updated = await request<Script>(base.value + 'apply', write('POST',
        {...body, replacement: replacement.value.trim(), confirmed: true}, props.csrf))
      emit('saved', updated)
      clear()
    } else {
      clear()
      selected.value = index
      occurrence.value = position
      const result = await request<Hint>(base.value + 'preview', write('POST', body, props.csrf))
      hint.value = result
      replacement.value = result.example
    }
  } catch (e) {
    if (e instanceof ApiError && [403,404,409].includes(e.status)) clear()
    feedback.value = message(e)
  } finally { emit('lock', false) }
}
</script>

<template>
  <section class="rewrite">
    <template v-if="scan?.matches.length">
      <h3>改写助手</h3>
      <p>本机规则建议 · 每次只修改一处，保存后自动复检。</p>
      <div v-for="(match,i) in scan.matches" :key="scan.id + '-' + i" class="hit">
        <button type="button" class="select-hit" :disabled="busy" :aria-expanded="!!hint && selected === i"
                @click="hint && selected === i ? clear() : change(i,0)">
          <span>{{ risks[match.risk] }} · {{ name(match.field) }}</span>
          <strong>{{ match.term }}</strong>
          <span>{{ hint && selected === i ? '收起' : '查看改写建议' }}</span>
        </button>
        <div v-if="hint && selected === i" class="guide">
          <b>{{ hint.category_name }} · {{ riskAction[hint.risk] }}</b>
          <p>{{ hint.platform_scope === 'general' ? '通用' : '本地推' }}规则 · 第 {{ hint.word_version }} 版</p>
          <p>{{ hint.reason }}{{ hint.advice }}</p>
          <div v-if="hint.count > 1" class="moves">
            <button type="button" :disabled="busy || !occurrence" @click="change(i,occurrence-1)">上一处</button>
            <span>{{ occurrence+1 }} / {{ hint.count }}</span>
            <button type="button" :disabled="busy || occurrence+1 >= hint.count" @click="change(i,occurrence+1)">下一处</button>
          </div>
          <div class="excerpt">{{ hint.before }}<mark>{{ hint.original }}</mark>{{ hint.after }}</div>
          <label>替换文字<input v-model="replacement" maxlength="160" :disabled="busy"></label>
          <b>修改后预览</b>
          <div class="excerpt">{{ hint.before }}<ins>{{ replacement.trim() }}</ins>{{ hint.after }}</div>
          <label class="confirm"><input type="checkbox" :disabled="busy || !replacement.trim()" v-model="confirmed"> 已核对语义和现场事实</label>
          <button type="button" class="button primary" :disabled="busy || !confirmed || !replacement.trim()"
                  @click="change(i,occurrence,true)">替换此处并复检</button>
        </div>
      </div>
    </template>
    <p v-if="feedback" role="alert" class="inline-message error">{{ feedback }}</p>
    <details @toggle="e => { opened = (e.target as HTMLDetailsElement).open; if (opened) loadHistory() }">
      <summary>助手记录（最近 20 次）</summary>
      <p v-if="historyError" role="alert">{{ historyError }}</p>
      <p v-else-if="!history.length">暂无采纳或改写记录。</p>
      <div v-for="(entry,i) in history" :key="i" class="entry">
        <b>{{ entry.field ? '改写 · ' + name(entry.field) : '采纳脚本建议' }}</b>
        <span v-if="entry.adapter"> · {{ entry.adapter === 'sim-chat-v1' ? '本机模拟模型' : '离线模板' }}</span>
        <span v-if="entry.template != null"> · 模板第 {{ entry.template }} 版</span>
        <p>{{ chinaTime(entry.created_at + 'Z') }}<template v-if="entry.revision"> · 修订 {{ entry.revision }}</template></p>
        <p v-if="entry.remaining != null">复检命中 {{ entry.remaining }} 项</p>
      </div>
    </details>
  </section>
</template>

<style scoped>
.rewrite,.guide{display:grid;gap:10px;min-width:0;overflow-wrap:anywhere}
.rewrite h3,.rewrite p{margin:0}.rewrite p,.excerpt{line-height:1.65;font-size:14px}
.hit{border:1px solid #cbdce7;border-radius:7px;min-width:0}
.select-hit{border:0;border-radius:7px;background:#f1f6f9;color:#244f68;width:100%;display:grid;gap:4px;text-align:left;padding:12px;font-size:14px;overflow-wrap:anywhere}
.select-hit strong{font-size:16px;color:#803613}.select-hit span:last-child{text-decoration:underline}
.guide,.entry{padding:12px}.entry{border-bottom:1px solid #dde5ec}
.excerpt{background:#f5f6f7;padding:10px;white-space:pre-wrap}
mark,ins{padding:2px;background:#ffeac6;color:#773307}ins{background:#daefe5;color:#185339}
.moves,.guide .confirm{display:flex;gap:8px;align-items:center;min-height:44px}
.moves{justify-content:space-between}.moves button{min-height:44px;border:1px solid #cad8e1;background:white;border-radius:5px}
.guide .confirm input{width:18px;height:18px;flex:none}
</style>
