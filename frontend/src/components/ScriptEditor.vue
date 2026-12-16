<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { channels, contentApi, fields, risks, states, type Channel, type Command, type IpOption, type Scan, type Scope, type Script, type ScriptContent } from '../api/content'
import ScriptMaterials from './ScriptMaterials.vue'
import type { MaterialReference } from '../api/materials'
import { chinaTime } from '../api/operations'
import ScriptDeals from "./ScriptDeals.vue"
import RewritePanel from './RewritePanel.vue'
import { aiPreviewEnabled, growthEnabled, ApiError, errorMessage, request, type Session } from '../api/workspace'

const props = defineProps<{ session: Session; scriptId?: string }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const model = ref<Script | null>(null)
const ips = ref<IpOption[]>([])
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const scan = ref<Scan | null>(null)
const scope = ref<Scope>('general')
const mediumReason = ref('')
const reviewReason = ref('')
const pendingAction = ref<'return' | 'revise' | null>(null)
const words = ref<{ word_version: number; items: { term: string; risk: keyof typeof risks; platform_scope: Scope }[] }>()
const historyOpen = ref(false)
const historyScope = ref<Scope | ''>('')
const historyRows = ref<(Scan & { created_at: string })[]>([])
const historyOffset = ref(0)
const historyMore = ref(false)
const historyLoading = ref(false)
const historyError = ref('')
const scanOutcomes = { blocked: '已拦截', clear: '已通过', needs_reason: '需要说明' }
const comparison = ref<[number | null, number | null]>([null, null])
const channelsOrder = Object.keys(channels) as Channel[]
const before = ['content_provider', 'construction_phase'] as const
const bodyKeys = ['main_content', 'opening', 'middle', 'ending'] as const
const sectionKeys = Object.keys(fields) as (keyof ScriptContent)[]
const text = (value: string | null | undefined) => value ?? ''
const lines = (value: string) => value.split('\n').map(line => line.trim()).filter(Boolean)
const joined = (value?: string[]) => value?.join('\n') ?? ''
const form = ref({
  ip_id: '', title: '', content_provider: '', construction_phase: '', main_content: '',
  opening: '', middle: '', ending: '', cover_title_reference: '', compliance_checklist: '', video_tag_references: '',
  platform_copy: { douyin: '', xiaohongshu: '', wechat_moments: '' },
  alternative_titles: { douyin: '', xiaohongshu: '', wechat_moments: '' },
})
const selectedIp = computed(() => ips.value.find(ip => ip.id === form.value.ip_id))
const writableIps = computed(() => ips.value.filter(ip => ip.can_write))
const canWriteSelectedIp = computed(() => selectedIp.value?.can_write === true)
const canEdit = computed(() => canWriteSelectedIp.value && (!model.value || ['draft', 'changes_requested'].includes(model.value.status)))
const canReview = computed(() => Boolean(props.session.user.roles.operator && model.value?.status === 'pending_review'))
const currentVersion = computed(() => model.value?.versions.find(version => version.version_no === model.value?.current_version_no))
const currentScope = computed(() => scope.value === 'general' ? '通用' : '通用与本地推')
const commandNames: Record<Command, string> = { submit: '提交审核', approve: '通过定稿', return: '退回修改', revise: '发起复修' }
const references = ref<MaterialReference[]>([])
const displayMaterials = computed({
  get: () => canEdit.value ? references.value : currentVersion.value?.materials ?? [],
  set: (value: MaterialReference[]) => { references.value = value },
})
const referencePayload = () => references.value.map(item => ({
  material_id: item.material_id, usage_position: item.usage_position?.trim() || null,
}))
const fingerprint = () => JSON.stringify([form.value, referencePayload()])
const original = ref('')
watch(() => form.value.ip_id, () => { if (!model.value) references.value = [] })
const dirty = computed(() => canEdit.value && fingerprint() !== original.value)
const displayScan = computed(() => !dirty.value && scan.value?.scope === scope.value &&
  (!canEdit.value || scan.value?.draft_revision === model.value?.revision) ? scan.value : null)
const medium = computed(() => displayScan.value?.matches.some(match => match.risk === 'medium'))

function syncForm(data: Script) {
  model.value = data
  const c = data.draft_content
  form.value = {
    ip_id: data.ip_id, title: data.title, content_provider: text(c.content_provider),
    construction_phase: text(c.construction_phase), main_content: text(c.main_content), opening: text(c.opening),
    middle: text(c.middle), ending: text(c.ending), cover_title_reference: text(c.cover_title_reference),
    compliance_checklist: joined(c.compliance_checklist), video_tag_references: joined(c.video_tag_references),
    platform_copy: { douyin: text(c.platform_copy.douyin), xiaohongshu: text(c.platform_copy.xiaohongshu), wechat_moments: text(c.platform_copy.wechat_moments) },
    alternative_titles: { douyin: joined(c.alternative_titles.douyin), xiaohongshu: joined(c.alternative_titles.xiaohongshu), wechat_moments: joined(c.alternative_titles.wechat_moments) },
  }
  references.value = data.materials
  original.value = fingerprint()
  scan.value = data.check
  comparison.value = [data.versions[1]?.version_no ?? null, data.versions[0]?.version_no ?? null]
}

function serialize() {
  const f = form.value
  const body: ScriptContent = {
    content_provider: f.content_provider || null, construction_phase: f.construction_phase || null,
    main_content: f.main_content || null, opening: f.opening || null, middle: f.middle || null, ending: f.ending || null,
    compliance_checklist: lines(f.compliance_checklist), platform_copy: f.platform_copy,
    cover_title_reference: f.cover_title_reference || null,
    alternative_titles: { douyin: lines(f.alternative_titles.douyin), xiaohongshu: lines(f.alternative_titles.xiaohongshu), wechat_moments: lines(f.alternative_titles.wechat_moments) },
    video_tag_references: lines(f.video_tag_references),
  }
  return { ip_id: f.ip_id, title: f.title.trim(), content: body, materials: referencePayload(), ...(model.value ? { expected_revision: model.value.revision } : {}) }
}

function problem(failure: unknown) {
  if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
  else {
    error.value = errorMessage(failure)
    if (failure instanceof ApiError && failure.payload && typeof failure.payload === 'object' && 'check' in failure.payload) {
      scan.value = failure.payload.check as Scan
    }
  }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await contentApi.list()
    ips.value = result.ips
    if (props.scriptId) {
      const data = await contentApi.detail(props.scriptId)
      syncForm(data)
      scope.value = data.check?.scope ?? 'general'
    } else {
      form.value.ip_id = writableIps.value[0]?.id ?? ''
      original.value = fingerprint()
    }
  } catch (failure) { problem(failure) }
  finally { loading.value = false }
}

function afterRewrite(data: Script) {
  syncForm(data)
  mediumReason.value = error.value = ''
  notice.value = '已保存并复检，当前命中 ' + (data.check?.matches.length ?? 0) + ' 项。'
  if (historyOpen.value) void loadHistory()
}

async function persist() {
  if (model.value && !dirty.value) return model.value
  if (!form.value.ip_id || !form.value.title.trim()) throw new ApiError(422, '请填写脚本标题并选择所属 IP。')
  const creating = !model.value
  const saved = await contentApi.save(serialize(), props.session.csrf_token, model.value?.id)
  syncForm(saved)
  if (creating) history.replaceState(null, '', '/scripts/' + saved.id)
  return saved
}

async function run(action: 'save' | 'check' | Command) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const draft = canEdit.value ? await persist() : model.value
    if (!draft) return
    if (action === 'save') notice.value = '草稿已保存。'
    else if (action === 'check') {
      scan.value = await contentApi.check(draft.id, draft.revision, scope.value, props.session.csrf_token)
      notice.value = '合规检测已完成。'
      if (historyOpen.value) void loadHistory()
    } else {
      const changed = await contentApi.act(draft.id, {
        action, expected_revision: draft.revision, scope: scope.value,
        reason: reviewReason.value.trim(), medium_reason: mediumReason.value.trim(),
      }, props.session.csrf_token)
      syncForm(changed)
      pendingAction.value = null
      reviewReason.value = ''
      mediumReason.value = ''
      notice.value = '操作成功，当前状态为' + states[changed.status] + '。'
    }
  } catch (failure) { problem(failure) }
  finally { busy.value = false }
}

async function showWords() {
  error.value = ''
  try { words.value = await contentApi.words(scope.value) }
  catch (failure) { problem(failure) }
}

async function loadHistory(offset = 0) {
  if (!model.value || historyLoading.value) return
  historyLoading.value = true
  historyError.value = ''
  const query = new URLSearchParams({ offset: String(offset) })
  if (historyScope.value) query.set('scope', historyScope.value)
  try {
    const data = await request<{ items: typeof historyRows.value; has_more: boolean }>(
      '/scripts/' + model.value.id + '/compliance-history?' + query,
    )
    historyRows.value = data.items
    historyMore.value = data.has_more
    historyOffset.value = offset
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else historyError.value = errorMessage(failure)
  } finally { historyLoading.value = false }
}

function fieldName(path: string) {
  const [field, channel] = path.split('.')
  const label = fields[field as keyof ScriptContent] ?? (field === 'title' ? '脚本标题' : field)
  return channel in channels ? label + ' · ' + channels[channel as Channel] : label
}
function formatted(value: unknown): string {
  if (value == null || value === '') return '—'
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.join('、') || '—'
  if (typeof value === 'object') return channelsOrder.map(channel =>
    channels[channel] + '：' + formatted((value as Record<string, unknown>)[channel])).join('\n')
  return String(value)
}
const diffs = computed(() => {
  const all = model.value?.versions ?? []
  const old = all.find(v => v.version_no === comparison.value[0])
  const next = all.find(v => v.version_no === comparison.value[1])
  if (!old || !next) return []
  const rows = sectionKeys.filter(key => JSON.stringify(old.content[key]) !== JSON.stringify(next.content[key]))
    .map(key => ({ label: fields[key], before: formatted(old.content[key]), after: formatted(next.content[key]) }))
  const referenceText = (items: MaterialReference[]) => items.map(item =>
    item.filename + (item.usage_position ? ' · ' + item.usage_position : '')).join('、') || '—'
  const oldRefs = old.materials.map(item => [item.material_id, item.usage_position])
  const nextRefs = next.materials.map(item => [item.material_id, item.usage_position])
  if (JSON.stringify(oldRefs) !== JSON.stringify(nextRefs)) {
    rows.push({ label: '素材引用', before: referenceText(old.materials), after: referenceText(next.materials) })
  }
  if (old.title !== next.title) rows.unshift({ label: '脚本标题', before: old.title, after: next.title })
  return rows
})

onMounted(load)
</script>

<template>
  <section class="content-area" aria-labelledby="editor-title">
    <a class="back-link" href="/scripts">返回脚本工坊</a>
    <header class="directory-heading editor-heading">
      <div><h1 id="editor-title">{{ model ? model.title : '新建脚本' }}</h1>
        <p class="page-description"><span class="status" :data-status="model?.status || 'draft'">{{ states[model?.status || 'draft'] }}</span>
          <span v-if="model?.current_version_no"> · 当前版本 v{{ model.current_version_no }}</span></p></div>
      <div v-if="!loading && (model || ips.length)" class="editor-actions">
        <template v-if="canEdit">
          <button type="button" class="button secondary" :disabled="busy" @click="run('save')">保存草稿</button>
          <button type="button" class="button primary" :disabled="busy" @click="run('submit')">提交审核</button>
        </template>
        <template v-else-if="canReview">
          <button type="button" class="button secondary" :disabled="busy" @click="pendingAction = 'return'">退回修改</button>
          <button type="button" class="button primary" :disabled="busy" @click="run('approve')">通过定稿</button>
        </template>
        <template v-else-if="model?.status === 'approved' && canWriteSelectedIp">
          <button type="button" class="button secondary" @click="pendingAction = 'revise'">发起复修</button>
          <a v-if="session.user.roles.operator && currentVersion" class="button primary"
             :href="'/schedule?version=' + currentVersion.id">安排排期</a>
        </template>
        <a v-else-if="model?.status === 'scheduled' && model.plan" class="button secondary"
           :href="'/schedule?date=' + encodeURIComponent(model.plan.scheduled_at)">查看排期</a>
      </div>
    </header>
    <ScriptDeals v-if="growthEnabled && model && session.user.roles.operator"
      :key="model.id" :script-id="model.id" @session-expired="emit('sessionExpired')" />
    <p v-if="loading" class="inline-message" role="status">正在读取脚本…</p>
    <p v-if="error" class="inline-message error editor-feedback" role="alert">{{ error }} <a v-if="displayScan?.matches.length" href="#compliance-scan">查看命中项</a></p>
    <p v-if="notice" class="inline-message success editor-feedback" role="status">{{ notice }}</p>
    <p v-if="!loading && !error && !scriptId && !writableIps.length" class="inline-message">当前账号没有可以编写脚本的 IP。</p>
    <template v-if="!loading && (model || (!scriptId && writableIps.length))">
      <div v-if="pendingAction" class="directory-surface review-prompt">
        <label>{{ pendingAction === 'return' ? '退回原因' : '复修原因' }}<textarea v-model="reviewReason" rows="2" maxlength="2000"></textarea></label>
        <div class="editor-actions"><button class="button secondary" @click="pendingAction = null; reviewReason = ''">取消</button>
          <button class="button primary" :disabled="busy || !reviewReason.trim()" @click="run(pendingAction)">确认{{ commandNames[pendingAction] }}</button></div>
      </div>
      <div class="script-editor-grid">
        <fieldset class="directory-surface script-fields" :disabled="!canEdit || busy">
          <legend class="sr-only">脚本内容</legend>
          <section class="script-section">
            <h2>脚本信息</h2>
            <div class="script-field-grid">
              <label>脚本标题<input v-model="form.title" maxlength="255"></label>
              <label>所属 IP<select v-model="form.ip_id" :disabled="Boolean(model)"><option v-for="ip in model ? ips : writableIps" :key="ip.id" :value="ip.id">{{ ip.canonical_name }}</option></select></label>
              <label v-for="key in before" :key="key">{{ fields[key] }}<input v-model="form[key]" maxlength="600"></label>
            </div>
          </section>
          <section class="script-section">
            <h2>脚本正文</h2>
            <label v-for="key in bodyKeys" :key="key">{{ fields[key] }}<textarea v-model="form[key]" :rows="key === 'main_content' ? 6 : 3" maxlength="15000"></textarea></label>
            <label>违禁词核查表<textarea v-model="form.compliance_checklist" rows="2" placeholder="人工核查事项，每行一项"></textarea></label>
          </section>
          <section class="script-section">
            <h2>多平台发布文案</h2>
            <label v-for="channel in channelsOrder" :key="channel">{{ channels[channel] }}发布文案
              <textarea v-model="form.platform_copy[channel]" rows="3" maxlength="15000"></textarea></label>
          </section>
          <section class="script-section">
            <h2>标题与标签</h2>
            <label>封面标题参考<input v-model="form.cover_title_reference" maxlength="600"></label>
            <div class="script-field-grid">
              <label v-for="channel in channelsOrder" :key="channel">{{ channels[channel] }}备选标题
                <textarea v-model="form.alternative_titles[channel]" rows="2" placeholder="每行一个标题"></textarea></label>
              <label>视频标签参考<textarea v-model="form.video_tag_references" rows="2" placeholder="每行一个标签"></textarea></label>
            </div>
          </section>
        </fieldset>
        <aside class="script-side">
          <ScriptMaterials v-model="displayMaterials" :ip-id="form.ip_id" :editable="canEdit && !busy"
                           :frozen="!canEdit" @session-expired="emit('sessionExpired')" />
          <section class="directory-surface script-section">
            <h2 id="compliance-scan">合规检测</h2>
            <a v-if="model?.topic_id" :href="'/topics#topic-' + model.topic_id">查看来源选题</a>
            <label>检测范围<select v-model="scope" :disabled="!canEdit || busy" @change="words = undefined; mediumReason = ''">
              <option value="general">通用</option><option value="local_ads">通用与本地推</option>
            </select></label>
            <button v-if="canEdit" type="button" class="button secondary" :disabled="busy" @click="run('check')">保存并检测</button>
            <p v-if="dirty && scan" class="page-description">草稿有更改，请重新检测。</p>
            <template v-if="displayScan">
              <p role="status" class="inline-message" :class="{ error: displayScan.outcome === 'blocked', success: displayScan.outcome === 'clear' }">
                词库 v{{ displayScan.word_version }} · {{ currentScope }} · {{ displayScan.matches.length }} 项命中</p>
              <ul v-if="displayScan.matches.length && !(aiPreviewEnabled && canEdit)" class="plain-list scan-matches">
                <li v-for="match in displayScan.matches" :key="match.field + ':' + match.term">
                  <span class="status" :data-status="match.risk">{{ risks[match.risk] }}</span>
                  <span>{{ match.term }} · {{ fieldName(match.field) }}</span>
                </li>
              </ul>
            </template>
            <RewritePanel v-if="aiPreviewEnabled && model && canWriteSelectedIp" :script="model"
                          :scan="canEdit ? displayScan : null" :busy="busy" :csrf="session.csrf_token"
                          @lock="busy = $event" @saved="afterRewrite" @session-expired="emit('sessionExpired')" />
            <label v-if="canEdit && medium && scope === scan?.scope">中风险说明<textarea v-model="mediumReason" rows="3" maxlength="2000"></textarea></label>
            <details @toggle="event => { if ((event.target as HTMLDetailsElement).open) showWords() }">
              <summary>查看当前词库</summary>
              <ul v-if="words" class="plain-list"><li v-for="item in words.items" :key="item.term + item.platform_scope">
                <span class="status" :data-status="item.risk">{{ risks[item.risk] }}</span> {{ item.term }}</li></ul>
            </details>
            <details v-if="model" @toggle="event => { historyOpen = (event.target as HTMLDetailsElement).open; if (historyOpen) loadHistory() }">
              <summary>检测历史</summary>
              <label>历史范围<select v-model="historyScope" :disabled="historyLoading" @change="loadHistory()">
                <option value="">全部范围</option><option value="general">通用</option><option value="local_ads">通用与本地推</option>
              </select></label>
              <p v-if="historyLoading" role="status">正在加载检测记录…</p>
              <p v-if="historyError" class="inline-message error" role="alert">{{ historyError }}</p>
              <button v-if="historyError" type="button" class="button secondary" @click="loadHistory()">重新加载检测历史</button>
              <p v-else-if="!historyLoading && !historyRows.length">该范围内没有检测记录。</p>
              <ul v-if="historyRows.length && !historyError" class="plain-list">
                <li v-for="row in historyRows" :key="row.id">
                  <a :href="'/settings/words?version=' + row.word_version">词库 v{{ row.word_version }}</a>
                  · {{ scanOutcomes[row.outcome] }} · {{ row.matches.length }} 项命中
                  <p>{{ row.scope === 'general' ? '通用' : '通用与本地推' }} · {{ chinaTime(row.created_at) }}</p>
                  <ul v-if="row.matches.length">
                    <li v-for="(match, index) in row.matches" :key="index">{{ match.term }} · {{ fieldName(match.field) }}</li>
                  </ul>
                </li>
              </ul>
              <div v-if="historyOffset || historyMore" class="operations-actions">
                <button type="button" class="button secondary" :disabled="historyLoading || !historyOffset" @click="loadHistory(historyOffset - 50)">上一页</button>
                <button type="button" class="button secondary" :disabled="historyLoading || !historyMore" @click="loadHistory(historyOffset + 50)">下一页</button>
              </div>
            </details>
          </section>
          <section v-if="selectedIp" class="directory-surface script-section">
            <h2>IP 风格卡</h2><p>{{ selectedIp.canonical_name }} · {{ selectedIp.positioning }}</p>
            <dl class="script-facts">
              <dt>说话风格</dt><dd>{{ selectedIp.voice }}</dd><dt>目标受众</dt><dd>{{ selectedIp.audience }}</dd>
              <dt>必谈话题</dt><dd>{{ joined(selectedIp.must_topics) || '—' }}</dd>
              <dt>禁谈话题</dt><dd>{{ joined(selectedIp.avoid_topics) || '—' }}</dd>
            </dl>
          </section>
          <section v-if="model" class="directory-surface script-section">
            <h2>审核与版本</h2>
            <p v-if="!model.versions.length" class="page-description">提交审核后会生成快照。</p>
            <details v-for="version in model.versions" :key="version.id">
              <summary>v{{ version.version_no }} · {{ version.title }}</summary>
              <dl class="script-facts"><template v-for="key in sectionKeys" :key="key">
                <dt>{{ fields[key] }}</dt><dd>{{ formatted(version.content[key]) }}</dd>
              </template></dl>
              <p class="asset-meta">素材快照</p>
              <ul v-if="version.materials.length" class="plain-list">
                <li v-for="item in version.materials" :key="item.material_id">
                  <a v-if="item.file_url" :href="item.file_url" target="_blank" rel="noopener">{{ item.filename }}</a>
                  <span v-else>{{ item.filename }}</span><span v-if="item.usage_position"> · {{ item.usage_position }}</span>
                </li>
              </ul>
              <p v-else class="asset-meta">无素材引用</p>
            </details>
            <ul v-if="model.reviews.length" class="plain-list reviews">
              <li v-for="(review, index) in model.reviews" :key="index">
                <strong>{{ commandNames[review.action] }} · v{{ review.version_no }}</strong>
                <span>{{ review.display_name }}</span><p v-if="review.reason">{{ review.reason }}</p>
              </li>
            </ul>
            <details v-if="model.versions.length > 1">
              <summary>比较两个版本</summary>
              <div class="version-select">
                <label>原版本<select v-model="comparison[0]"><option v-for="version in model.versions" :key="version.id" :value="version.version_no">v{{ version.version_no }}</option></select></label>
                <label>对比版本<select v-model="comparison[1]"><option v-for="version in model.versions" :key="version.id" :value="version.version_no">v{{ version.version_no }}</option></select></label>
              </div>
              <p v-if="!diffs.length" class="page-description">所选版本没有内容差异。</p>
              <ul v-else class="plain-list version-diff"><li v-for="diff in diffs" :key="diff.label">
                <strong>{{ diff.label }}</strong><p>原文：{{ diff.before }}</p><p>改为：{{ diff.after }}</p></li></ul>
            </details>
          </section>
        </aside>
      </div>
    </template>
    <button v-if="!loading && error && !model && scriptId" class="button secondary" @click="load">重新读取</button>
  </section>
</template>
