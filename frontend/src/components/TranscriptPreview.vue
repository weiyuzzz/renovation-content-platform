<script setup lang="ts">
import { ref, watch } from 'vue'
import { ApiError, errorMessage, request, write } from '../api/workspace'

type Fields = { hook_type: string; structure: string[]; tempo: string; conversion_action: string; conclusion: string }
type Preview = {
  count: number
  cards: { key: string; label: string; tag: string | null; number: number | null; quote: string | null }[]
  fields: Fields
}
const props = defineProps<{video: string; ip: string; csrf: string; disabled: boolean}>()
const emit = defineEmits<{ fill: [fields: Fields]; sessionExpired: [] }>()
const source = ref('')
const authorized = ref(false)
const pending = ref(false)
const error = ref('')
const result = ref<Preview>()
const sample = '防水做完就能贴砖吗？明明做了防水，墙角却还在渗水。对照现场检查记录，找到管根处的水迹。贴砖前请核对验收单。'
watch(source, () => { authorized.value = false })
watch([source, authorized], () => { result.value = undefined; error.value = '' })

async function preview() {
  if (pending.value || props.disabled || !authorized.value || !source.value.trim()) return
  pending.value = true
  error.value = ''
  try {
    result.value = await request<Preview>('/benchmark/videos/' + props.video + '/transcript',
      write('POST', { target_ip_id: props.ip, text: source.value, authorized: true }, props.csrf))
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { pending.value = false }
}
</script>

<template>
  <details class="transcript">
    <summary>文稿拆解助手 · 本机规则</summary>
    <div class="steps">
      <p>仅分析粘贴的文字，不读取视频或判定爆款。预览原稿不入库。切换目标 IP 会清空文稿。</p>
      <label>获权文稿<textarea v-model="source" rows="5" maxlength="12000" :disabled="pending || disabled"
        placeholder="粘贴已脱敏的口播稿，按句末标点或换行分段"></textarea></label>
      <div class="operations-actions">
        <small>{{ source.length }} / 12000</small>
        <button type="button" class="button secondary" :disabled="!!source || pending || disabled" @click="source = sample">填入防水示例</button>
        <button type="button" class="button secondary" :disabled="!source || pending || disabled" @click="source = ''">清空文稿</button>
      </div>
      <label class="rights"><input type="checkbox" v-model="authorized" :disabled="pending || disabled || !source.trim()">我有权使用这份文稿，且已脱敏</label>
      <button type="button" class="button primary" :disabled="pending || disabled || !authorized || !source.trim()" @click="preview">预览文稿拆解</button>
      <p v-if="error" role="alert">{{ error }}</p>
      <template v-if="result">
        <h4>原文依据 · 共 {{ result.count }} 句</h4>
        <div v-for="item in result.cards" :key="item.key" class="excerpt">
          <b>{{ item.label }}</b>
          <template v-if="item.number">
            <span>第 {{ item.number }} 句 · {{ item.tag }}</span>
            <blockquote>{{ item.quote }}</blockquote>
          </template>
          <span v-else>未识别，请人工核对</span>
        </div>
        <p>{{ result.fields.conclusion }}</p>
        <p>证据线索需要核实。仅填入分类、句序和建议，保留手写内容。请编辑后再保存。</p>
        <button type="button" class="button primary" :disabled="disabled" @click="emit('fill', result.fields)">填入空白字段</button>
      </template>
    </div>
  </details>
</template>

<style scoped>
.transcript{background:#f3f7fa;border:1px solid #cfdee9;border-radius:8px;padding:0 14px;min-width:0;overflow-wrap:anywhere}
summary{cursor:pointer;padding:14px 0;color:#234d69;font-weight:600}
.steps,.excerpt{display:grid;gap:10px;min-width:0}
.steps{padding-bottom:14px;font-size:14px;line-height:1.65}
.steps p,.steps h4,blockquote{margin:0}
.excerpt{background:white;border-left:3px solid #7695ac;padding:12px;gap:4px}
.excerpt span,small{color:#465f74}
.steps .rights{display:flex;align-items:center;gap:8px;min-height:44px}
.steps .rights input{width:18px;height:18px;flex:none}
.steps button{min-height:44px}
[role=alert]{color:#942b18}
@media(min-width:760px){.steps>.button{justify-self:start}}
</style>
