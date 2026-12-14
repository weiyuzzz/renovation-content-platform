<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { isMock, ApiError, errorMessage, request, write, type Session } from '../api/workspace'
import UserDirectory from './UserDirectory.vue'
import { managedRoleNames, type AccessState } from '../api/users'
import { chinaTime, downloadJson, sourceNames, type DataSource } from '../api/operations'

type Section = 'users' | 'words' | 'audit' | 'migration'
type Scope = 'general' | 'local_ads'
interface Term { term: string; risk: 'high' | 'medium' | 'low'; category: 'absolute' | 'promise' | 'competitor'; platform_scope: Scope; enabled: boolean }
interface Versions { active_version: number; versions: { version_no: number }[]; items: Term[] }
interface AuditRow { id: string; display_name: string; action: string; object_type: string; object_id: string; created_at: string; outcome: string; access_change?: {before: AccessState | null; after: AccessState} }
interface AuditData { items: AuditRow[]; users: { id: string; display_name: string }[]; has_more: boolean }
interface Report {
  preview_hash?: string; source: DataSource; mapping_version: string; counts: { ready: number; skipped: number; error: number }
  rows: { row: number; source_key: string | null; ip_id: string | null; status: 'ready' | 'skipped' | 'error'; issues: { field: string; code: string }[] }[]
  by_ip: { ip_id: string; ready: number; skipped: number; error: number }[]
  created?: number; skipped?: number
}

const props = defineProps<{ session: Session; view: Section }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const operator = computed(() => !!props.session.user.roles.operator)
const auditAccess = computed(() => operator.value || !!props.session.user.roles.owner)
const names = { users: '用户与授权', words: '合规词库', audit: '操作审计', migration: '飞书迁移' }
const riskNames = { high: '高风险', medium: '中风险', low: '低风险' }
const scopeNames = { general: '通用', local_ads: '本地推' }
const categoryNames = { absolute: '绝对化用语', promise: '功效承诺', competitor: '贬低同行' }
const rowNames = { ready: '可导入', skipped: '已存在', error: '需修正' }
const issueNames: Record<string, string> = {
  INVALID_TEXT: '请去掉键首尾空格并填写有效内容', DUPLICATE_SOURCE_KEY: '批次内来源键重复', UNKNOWN_IP_KEY: '找不到 IP 映射',
  IMPORT_CONFLICT: '来源键已存在，内容不同', missing: '缺少必填字段',
  extra_forbidden: '模板没有此字段', string_type: '应填写文本', list_type: '应填写数组',
  string_too_short: '内容为空', string_too_long: '超过长度限制', model_type: '应填写 JSON 对象',
}
const versions = ref<Versions>()
const requested = ref(0)
const wordScope = ref('')
const editing = ref(false)
const terms = ref<Term[]>([])
const auditData = ref<AuditData>()
const offset = ref(0)
const auditFilter = ref({ actor_id: '', action: '', object_id: '', start: '', end: '' })
const auditQuery = ref('')
const template = isMock ? 'fixture-v1' : 'draft-v1'
const mode = ref<'mock' | 'manual'>(isMock ? 'mock' : 'manual')
const json = ref('')
const report = ref<Report>()
const prepared = ref<object>()
const ipNames = ref<Record<string, string>>({})
const loaded = ref(false)
const busy = ref(false)
const notice = ref('')
const error = ref('')
const visibleTerms = computed(() => (versions.value?.items ?? []).filter(term => !wordScope.value || term.platform_scope === wordScope.value))

function describeAccess(state: AccessState) {
  const roles = state.roles.map(role => managedRoleNames[role]).join('、') || '无角色'
  const ips = state.ip_ids.map(id => ipNames.value[id] ?? id).join('、') || '无授权 IP'
  return (state.enabled ? '启用' : '停用') + ' · ' + roles + ' · ' + ips
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await action() }
  catch (failure) {
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else error.value = failure instanceof SyntaxError ? 'JSON 格式有误，请检查后重试。' : errorMessage(failure)
  } finally { busy.value = false }
}

async function loadWords(version?: number) {
  const data = await request<Versions>('/settings/word-versions' + (version ? '?version=' + version : ''))
  versions.value = data
  requested.value = version ?? data.active_version
  editing.value = false
  loaded.value = true
}

function beginEditing() {
  terms.value = (versions.value?.items ?? []).map(term => ({ ...term }))
  editing.value = true
}

function addTerm() {
  terms.value.push({ term: '', risk: 'medium', category: 'absolute', platform_scope: 'general', enabled: true })
  requestAnimationFrame(() => document.getElementById('term-' + (terms.value.length - 1))?.focus())
}

function publish(restore?: number) {
  const active = versions.value?.active_version
  if (!active) return
  void run(async () => {
    const data = await request<{ word_version: number }>('/settings/word-versions', write('POST', {
      expected_version: active, ...(restore ? { restore_version: restore } : { terms: terms.value }),
    }, props.session.csrf_token))
    await loadWords()
    notice.value = restore ? `已从 v${restore} 恢复并发布为 v${data.word_version}。` : `已发布词库 v${data.word_version}。`
  })
}

async function loadAudit(page: number, params = auditQuery.value) {
  const query = new URLSearchParams(params)
  query.set('offset', String(page))
  auditData.value = await request<AuditData>('/settings/audit?' + query)
  auditQuery.value = params
  offset.value = page
  loaded.value = true
}

function filterAudit() {
  void run(async () => {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(auditFilter.value)) {
      if (!value.trim()) continue
      params.set(key, key === 'start' || key === 'end' ? new Date(value).toISOString() : value.trim())
    }
    await loadAudit(0, params.toString())
  })
}

function resetReport() {
  report.value = undefined
  prepared.value = undefined
}

function readFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  resetReport()
  json.value = ''
  input.value = ''
  void run(async () => {
    if (file.size > 3000000) {
      error.value = '文件超过 3 MB，请拆分批次。'
      return
    }
    json.value = await file.text()
  })
}

function preview() {
  resetReport()
  void run(async () => {
    const body = mode.value === 'mock' ? { mapping_version: 'fixture-v1' } : JSON.parse(json.value)
    if (!body || body.mapping_version !== template || (mode.value === 'manual' && !Array.isArray(body.records))) {
      error.value = `请使用 ${template} 模板，填写 records 数组。`
      return
    }
    report.value = await request<Report>('/migration/feishu/preflight', write('POST', body, props.session.csrf_token))
    prepared.value = isMock ? body : { ...body, preview_hash: report.value.preview_hash }
    notice.value = '预检完成。'
  })
}

function apply() {
  if (!report.value || report.value.counts.error || !prepared.value) return
  void run(async () => {
    try {
      const response = await request<Report>('/migration/feishu/apply', write('POST', prepared.value, props.session.csrf_token))
      report.value = response
      prepared.value = undefined
      notice.value = `新增 ${response.created} 条草稿，跳过 ${response.skipped} 条已存在记录。`
    } catch (failure) {
      if (failure instanceof ApiError && (failure.payload as Report | null)?.rows) report.value = failure.payload as Report
      throw failure
    }
  })
}

function sample() {
  void run(async () => downloadJson(`feishu-${template}.json`, await request('/migration/feishu/sample')))
}

onMounted(() => {
  if (props.view === 'words') {
    const version = Number(new URLSearchParams(location.search).get('version'))
    void run(() => loadWords(Number.isSafeInteger(version) && version > 0 ? version : undefined))
  }
  if ((props.view === 'audit' && auditAccess.value) || (props.view === 'migration' && operator.value)) {
    void run(async () => {
      const requests = [request<{ items: { id: string; canonical_name: string }[] }>('/ips')
        .then(data => { ipNames.value = Object.fromEntries(data.items.map(ip => [ip.id, ip.canonical_name])) })]
      if (props.view === 'audit') requests.push(loadAudit(0))
      await Promise.all(requests)
    })
  }
})
</script>

<template>
  <section class="operations-workspace" :aria-busy="busy">
    <header class="page-title"><h1>{{ names[view] }}</h1>
      <p v-if="view === 'users'">维护账号、角色和可访问的 IP 范围。</p>
      <p v-else-if="view === 'words'">发布后的词库会用于后续检测，历史扫描仍引用当时的版本。</p>
      <p v-else-if="view === 'audit'">按操作者、操作、对象或时间查找审计记录。</p>
      <p v-else>校验来源键与 IP，核对通过后按批次导入脚本草稿。</p>
    </header>
    <nav class="operations-tabs settings-tabs" aria-label="系统设置">
      <a v-if="operator" href="/settings/users" :aria-current="view === 'users' ? 'page' : undefined">用户与授权</a>
      <a href="/settings/words" :aria-current="view === 'words' ? 'page' : undefined">合规词库</a>
      <a v-if="auditAccess" href="/settings/audit" :aria-current="view === 'audit' ? 'page' : undefined">操作审计</a>
      <a v-if="operator" href="/settings/migration" :aria-current="view === 'migration' ? 'page' : undefined">飞书迁移</a>
    </nav>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="notice" class="inline-message success" role="status">{{ notice }}</p>
    <p v-if="busy && !loaded && view !== 'migration'" role="status">正在加载…</p>

    <UserDirectory v-if="view === 'users'" :session="session" @session-expired="emit('sessionExpired')" />

    <template v-else-if="view === 'words'">
      <button v-if="error && !versions" class="button secondary" @click="run(() => loadWords())">重新加载</button>
      <template v-if="versions">
        <div class="operations-filters">
          <p v-if="!versions.items.length">尚未配置词条，请先编辑并发布通用词库。配置前仅能保存草稿。</p>
          <label>查看版本<select :value="requested" :disabled="busy || editing" @change="run(() => loadWords(Number(($event.target as HTMLSelectElement).value)))">
            <option v-for="version in versions.versions" :key="version.version_no" :value="version.version_no">
              v{{ version.version_no }}{{ version.version_no === versions.active_version ? '（生效中）' : '' }}
            </option>
          </select></label>
          <label v-if="!editing">词条范围<select v-model="wordScope">
            <option value="">全部范围</option><option v-for="(name, key) in scopeNames" :key="key" :value="key">{{ name }}</option>
          </select></label>
          <button v-if="operator && !editing && requested === versions.active_version" class="button primary" :disabled="busy" @click="beginEditing">编辑词条</button>
          <button v-if="operator && !editing && requested !== versions.active_version" class="button primary" :disabled="busy"
            @click="publish(requested)">恢复此版本并发布</button>
        </div>
        <form v-if="editing" class="operations-form" @submit.prevent="publish()">
          <p>停用会保留词条但跳过匹配。发布后新版立即用于检测。</p>
          <div v-for="(term, index) in terms" :key="index" class="operations-filters word-edit-row">
            <label>词条<input :id="'term-' + index" v-model="term.term" required maxlength="160"></label>
            <label>风险<select v-model="term.risk"><option v-for="(name, key) in riskNames" :key="key" :value="key">{{ name }}</option></select></label>
            <label>分类<select v-model="term.category"><option v-for="(name, key) in categoryNames" :key="key" :value="key">{{ name }}</option></select></label>
            <label>适用范围<select v-model="term.platform_scope"><option v-for="(name, key) in scopeNames" :key="key" :value="key">{{ name }}</option></select></label>
            <label>生效状态<select v-model="term.enabled">
              <option :value="true">启用</option><option :value="false">停用</option>
            </select></label>
            <button type="button" class="button secondary" :aria-label="'移除词条 ' + (term.term || index + 1)" @click="terms.splice(index, 1)">移除</button>
          </div>
          <div class="operations-actions">
            <button type="button" class="button secondary" :disabled="terms.length >= 1000 || busy" @click="addTerm">新增词条</button>
            <button class="button primary" :disabled="busy || !terms.some(term => term.enabled && term.platform_scope === 'general')">发布新版本</button>
            <button type="button" class="button secondary" :disabled="busy" @click="editing = false">取消编辑</button>
          </div>
          <p v-if="!terms.some(term => term.enabled && term.platform_scope === 'general')">请至少启用一个通用词条。</p>
        </form>
        <section v-else class="operations-results" aria-label="词条列表">
          <p v-if="!visibleTerms.length">此版本在所选范围内没有词条。</p>
          <div v-for="term in visibleTerms" :key="term.term + term.platform_scope" class="operations-row operations-word">
            <strong>{{ term.term }}</strong><span>{{ riskNames[term.risk] }}</span><span>{{ categoryNames[term.category] }}</span><span>{{ scopeNames[term.platform_scope] }}</span><span>{{ term.enabled ? '启用' : '停用' }}</span>
          </div>
        </section>
      </template>
    </template>

    <template v-else-if="view === 'audit'">
      <p v-if="!auditAccess">当前角色没有审计查询权限。</p>
      <template v-else>
        <form class="operations-filters" @submit.prevent="filterAudit">
          <label>操作者<select v-model="auditFilter.actor_id">
            <option value="">全部人员</option>
            <option v-for="user in auditData?.users" :key="user.id" :value="user.id">{{ user.display_name }}</option>
          </select></label>
          <label>操作代码<input v-model="auditFilter.action" maxlength="64" placeholder="例如 topic.create"></label>
          <label>对象 ID<input v-model="auditFilter.object_id" maxlength="128"></label>
          <label>起始时间（本机时区）<input v-model="auditFilter.start" type="datetime-local"></label>
          <label>结束时间（本机时区）<input v-model="auditFilter.end" type="datetime-local"></label>
          <button class="button primary" :disabled="busy">查询日志</button>
        </form>
        <section v-if="auditData" aria-label="审计记录" class="operations-results">
          <p v-if="!auditData.items.length">没有符合条件的审计记录。</p>
          <div v-for="row in auditData.items" :key="row.id" class="operations-row operations-audit">
            <div><strong>{{ row.action }}</strong><p>{{ row.object_type }} · {{ row.object_id }}</p></div>
            <div>{{ row.display_name }} · {{ row.outcome === 'success' ? '成功' : row.outcome }}</div><time :datetime="row.created_at">{{ chinaTime(row.created_at) }}</time>
            <details v-if="row.access_change" class="access-audit-detail">
              <summary>授权变更</summary>
              <p v-if="row.access_change.before">变更前　{{ describeAccess(row.access_change.before) }}</p>
              <p>变更后　{{ describeAccess(row.access_change.after) }}</p>
            </details>
          </div>
          <div v-if="offset || auditData.has_more" class="operations-actions">
            <button type="button" class="button secondary" :disabled="busy || !offset" @click="run(() => loadAudit(offset - 50))">上一页</button>
            <span>第 {{ offset / 50 + 1 }} 页</span>
            <button type="button" class="button secondary" :disabled="busy || !auditData.has_more" @click="run(() => loadAudit(offset + 50))">下一页</button>
          </div>
        </section>
      </template>
    </template>

    <template v-else>
      <p v-if="!operator">当前角色没有飞书迁移权限。</p>
      <template v-else>
        <form class="operations-form" @submit.prevent="preview">
          <label>数据来源<select v-model="mode" :disabled="busy" @change="resetReport">
            <option v-if="isMock" value="mock">内置模拟数据</option><option value="manual">人工 JSON（{{ template }}）</option>
          </select></label>
          <p v-if="!isMock">每批最多 200 行。source_table 填固定表标识，source_key 填原记录唯一键，ip_key 填档案标准名。仅导入草稿，不包含历史审批、附件和发布状态。</p>
          <label v-if="mode === 'manual'">读取模板文件<input type="file" accept=".json,application/json" :disabled="busy" @change="readFile"></label>
          <label v-if="mode === 'manual'">迁移 JSON<textarea v-model="json" maxlength="3000000" rows="7" required :disabled="busy" @input="resetReport"></textarea></label>
          <div class="operations-actions">
            <button class="button primary" :disabled="busy">运行预检</button>
            <button type="button" class="button secondary" :disabled="busy" @click="sample">下载示例模板</button>
          </div>
        </form>
        <section v-if="report" aria-labelledby="migration-title" class="operations-detail">
          <h2 id="migration-title">预检报告</h2>
          <p>{{ sourceNames[report.source] }} · {{ report.mapping_version }} · 可导入 {{ report.counts.ready }} 条 · 已存在 {{ report.counts.skipped }} 条 · 需修正 {{ report.counts.error }} 条</p>
          <div v-if="report.by_ip.length">
            <h3>按 IP 核对</h3>
            <ul><li v-for="ip in report.by_ip" :key="ip.ip_id">
              {{ ipNames[ip.ip_id] ?? ip.ip_id }} · 可导入 {{ ip.ready }} · 已存在 {{ ip.skipped }} · 需修正 {{ ip.error }}
            </li></ul>
          </div>
          <div class="operations-actions">
            <button type="button" class="button primary" :disabled="busy || !prepared || !!report.counts.error || !report.counts.ready" @click="apply">导入草稿</button>
            <button type="button" class="button secondary" @click="downloadJson('feishu-preflight.json', report)">下载报告</button>
          </div>
          <div class="operations-results">
            <div v-for="row in report.rows" :key="row.row" class="operations-row">
              <strong>第 {{ row.row }} 行 · {{ rowNames[row.status] }}</strong>
              <p v-if="row.source_key">{{ row.source_key }}</p>
              <ul v-if="row.issues.length"><li v-for="issue in row.issues" :key="issue.field + issue.code">{{ issue.field || '记录' }} · {{ issueNames[issue.code] ?? issue.code }}</li></ul>
            </div>
          </div>
        </section>
      </template>
    </template>
  </section>
</template>
