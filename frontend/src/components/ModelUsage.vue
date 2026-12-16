<script setup lang="ts">
import { ref } from 'vue'
import { states, type State } from '../api/content'
import { chinaTime, type IpOption } from '../api/operations'
import { ApiError, errorMessage, request, write, type Session } from '../api/workspace'

interface Policy { enabled: boolean; daily_calls: number; budget_fen: number; revision: number }
interface Report {
  users: { id: string; username: string; display_name: string }[]
  day: string; user_id: string; policy: Policy; reserve_fen: number
  usage: { calls: number; spent_fen: number; tokens: number }
  recent: { created_at: string; title: string; state: string; reason: string | null; cost_fen: number
    input_tokens: number | null; output_tokens: number | null; adapter: string
    script_id: string | null; status: State; revision: number }[]
}
const props = defineProps<{ ips: IpOption[]; session: Session }>()
const emit = defineEmits<{ sessionExpired: []; updated: [] }>()
const operator = !!props.session.user.roles.operator
const ip = ref(props.ips[0].id)
const user = ref(props.session.user.id)
const report = ref<Report>()
const form = ref<Policy>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const labels: Record<string, string> = {
  reserved: '额度预留', preview: '已预览，未采纳', accepted: '已采纳', comparison: '仅对比',
  rejected: '未采纳', failed: '失败', invalidated: '返回时已失效',
  facts: '事实待核实', style: '不符合人设', risk: '合规风险',
  MODEL_TIMEOUT: '响应超时', SUGGESTION_LIMIT: '请求限流', SUGGESTION_FAILED: '响应异常',
}

async function load(save = false, usageOnly = false) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  const path = '/topics/model/' + ip.value
  try {
    if (save && form.value) {
      await request(path + '/' + user.value, write('PUT', form.value, props.session.csrf_token))
      emit('updated')
      notice.value = '模拟调用配置已保存。'
    }
    const data = await request<Report>(path + '?user_id=' + user.value)
    report.value = data
    if (!usageOnly) form.value = { ...data.policy }
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    error.value = errorMessage(e)
    report.value = form.value = undefined
    user.value = props.session.user.id
  } finally { busy.value = false }
}

function refreshUsage() {
  if (report.value) void load(false, true)
}
defineExpose({ refreshUsage })
</script>

<template>
  <details class="model-panel" @toggle="!report && ($event.target as HTMLDetailsElement).open && load()">
    <summary>模拟模型 · 授权与用量</summary>
    <p>本机固定响应，无外部请求和实际扣费。只影响脚本建议中的模拟调用，离线模板始终可用。</p>
    <div class="operations-filters">
      <label>用量所属 IP<select v-model="ip" :disabled="busy" @change="user = session.user.id; load()">
        <option v-for="item in ips" :key="item.id" :value="item.id">{{ item.canonical_name }}</option>
      </select></label>
      <label v-if="report">调用账号<select v-model="user" :disabled="busy || !operator" @change="load()">
        <option v-for="item in report.users" :key="item.id" :value="item.id">{{ item.display_name }}（{{ item.username }}）</option>
      </select></label>
      <button type="button" class="button secondary" :disabled="busy" @click="load()">刷新用量</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="busy" role="status">正在同步…</p>
    <template v-else-if="report && form">
      <div class="totals">
        <strong>{{ report.policy.enabled ? '已授权' : '未授权' }} · {{ report.day }}（北京）</strong>
        <span>调用 {{ report.usage.calls }} / {{ report.policy.daily_calls }} 次</span>
        <span>模拟用量 {{ report.usage.tokens }} token</span>
        <span>模拟支出含预留 {{ report.usage.spent_fen }} / {{ report.policy.budget_fen }} 分</span>
      </div>
      <p>每次预留 {{ report.reserve_fen }} 分。成功按每 400 token 计 1 分，向上取整。失败只计次数。新配置会使旧预览失效。</p>
      <form v-if="operator" class="operations-filters" @submit.prevent="load(true)">
        <label class="switch"><input v-model="form.enabled" type="checkbox">允许模拟调用</label>
        <label>每日次数上限<input v-model.number="form.daily_calls" type="number" min="0" max="1000" required></label>
        <label>每日模拟预算（分）<input v-model.number="form.budget_fen" type="number" min="0" max="100000" required></label>
        <button class="button primary">保存调用配置</button>
      </form>
      <p v-if="notice" role="status">{{ notice }}</p>
      <h3>最近 20 次模拟调用</h3>
      <p v-if="!report.recent.length">尚无模拟记录。授权后可在下方选题中点击「模拟模型建议」。</p>
      <section v-for="(row, index) in report.recent" :key="index">
        <strong>{{ row.title }} · {{ labels[row.state] }}</strong>
        <span v-if="row.reason"> · {{ labels[row.reason] || '来源或权限发生变化' }}</span>
        <p>{{ chinaTime(row.created_at) }} · {{ row.adapter }} · 输入 {{ row.input_tokens ?? '—' }} / 输出 {{ row.output_tokens ?? '—' }} · {{ row.cost_fen }} 分</p>
        <a v-if="row.script_id" :href="'/scripts/' + row.script_id">查看脚本 · {{ states[row.status] }} · 修订 {{ row.revision }}</a>
      </section>
    </template>
  </details>
</template>

<style scoped>
.model-panel { padding: 12px 16px; background: var(--paper); border: 1px solid var(--line); overflow-wrap: anywhere; }
summary { cursor: pointer; padding: 8px 0; font-weight: 600; color: var(--accent-hover); }
p { font-size: 14px; margin: 8px 0; color: var(--muted); }
.totals { display: flex; gap: 8px 20px; flex-wrap: wrap; margin-top: 16px; background: var(--tint); padding: 12px; }
label.switch { display: flex; align-items: center; gap: 8px; min-height: 44px; }
.switch input { width: 18px; height: 18px; min-height: 18px; flex: none; }
section { padding: 12px 0; border-top: 1px solid var(--line); }
h3 { font-size: 16px; margin: 18px 0 6px; }
a { color: var(--accent-hover); }
[role=alert] { color: var(--danger); }
</style>
