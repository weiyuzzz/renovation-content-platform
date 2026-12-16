<script setup lang="ts">
import CreativeStudio from './CreativeStudio.vue'
import ModelUsage from './ModelUsage.vue'
import TopicDiscovery from './TopicDiscovery.vue'
import TranscriptPreview from './TranscriptPreview.vue'
import TopicSuggestion from './TopicSuggestion.vue'
import { aiPreviewEnabled, isMock } from '../api/workspace'
import { computed, onMounted, ref } from 'vue'
import { ApiError, errorMessage, request, write, type Session } from '../api/workspace'
import { sourceNames, chinaTime, type IpOption, type DataSource } from '../api/operations'

interface Account {
  id: string; name: string; platform: string; source: DataSource
  follower_count: string | null; direction: string | null; notes: string | null
}
interface Video {
  id: string; account_name: string; platform: string; url: string; source: DataSource; collected_at: string
  views: string | null; likes: string | null; comments: string | null
}
interface Analysis {
  id: string; target_ip_id: string; hook_type: string; structure: string[]
  tempo: string; conversion_action: string; conclusion: string
}
type Status = 'pending' | 'scheduled' | 'discarded'
interface Topic {
  id: string; video_id: string; target_ip_id: string; ip_name: string; title: string; description: string | null
  status: Status; scripts: { id: string; title: string }[]
}
interface Catalog { accounts: Account[]; videos: Video[]; ips: IpOption[]; has_more: boolean }
interface ImportResult { accounts_created: number; accounts_skipped: number; videos_created: number; videos_skipped: number }

const props = defineProps<{ session: Session; view: 'benchmark' | 'topics' }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const canImport = computed(() => !!props.session.user.roles.operator)
const topicStatuses: Record<Status, string> = { pending: '待写', scheduled: '已排期', discarded: '已废弃' }
const catalog = ref<Catalog>()
const topics = ref<Topic[]>([])
const topicSearch = ref('')
const visibleTopics = computed(() => {
  const term = topicSearch.value.trim().toLocaleLowerCase()
  return topics.value.filter(row => [row.title, row.description, row.ip_name].some(v => v?.toLocaleLowerCase().includes(term)))
})
const modelIps = ref<string[]>([])
const panel = ref<InstanceType<typeof ModelUsage>>()
const ips = ref<IpOption[]>([])
const writableIps = computed(() => ips.value.filter(ip => ip.can_write))
const canEdit = (id: string) => writableIps.value.some(ip => ip.id === id)
const source = ref('')
const accountId = ref('')
const query = ref('')
const topicStatus = ref('')
const topicIp = ref('')
const offset = ref(0)
const busy = ref(false)
const initialized = ref(false)
const error = ref('')
const notice = ref('')
const importInput = ref('')
const showImport = ref(false)
const selected = ref<Video>()
const analyses = ref<Analysis[]>([])
const analysisReady = ref(false)
const topicFrom = ref('')
const topicForm = ref({ title: '', description: '' })
const analysisForm = ref({ target_ip_id: '', hook_type: '', structure: '', tempo: '', conversion_action: '', conclusion: '' })
const analysisHeading = ref<HTMLElement>()
const currentAccount = computed(() => catalog.value?.accounts.find(row => row.id === accountId.value))

function filterSource() {
  accountId.value = ''
  void run(() => loadCatalog(0))
}

async function run(action: () => Promise<void>, resetNotice = true) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  if (resetNotice) notice.value = ''
  try { await action() }
  catch (failure) {
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else error.value = failure instanceof SyntaxError ? 'JSON 格式有误，请检查后重试。' : errorMessage(failure)
  } finally { busy.value = false }
}

async function loadCatalog(page: number) {
  const params = new URLSearchParams({ q: query.value, offset: String(page) })
  if (source.value) params.set('source', source.value)
  if (accountId.value) params.set('account_id', accountId.value)
  catalog.value = await request<Catalog>('/benchmark?' + params)
  offset.value = page
  ips.value = catalog.value.ips
  initialized.value = true
}

async function loadTopics() {
  const params = new URLSearchParams()
  if (topicStatus.value) params.set('status', topicStatus.value)
  if (topicIp.value) params.set('ip_id', topicIp.value)
  const response = await request<{ items: Topic[]; ips: IpOption[]; model_ips?: string[] }>('/topics?' + params)
  modelIps.value = response.model_ips || []
  topics.value = response.items
  ips.value = response.ips
  initialized.value = true
}

async function selectVideo(video: Video) {
  assisted.value = false
  selected.value = video
  analysisReady.value = false
  analyses.value = []
  topicFrom.value = ''
  analysisForm.value = { target_ip_id: '', hook_type: '', structure: '', tempo: '', conversion_action: '', conclusion: '' }
  analysisHeading.value?.focus()
  await run(async () => { await readAnalyses(); analysisHeading.value?.focus() })
}

async function readAnalyses() {
  if (!selected.value) return
  analyses.value = (await request<{ items: Analysis[] }>(`/benchmark/videos/${selected.value.id}/analyses`)).items
  analysisReady.value = true
}

const assisted = ref(false)
function fillAnalysis(fields: Pick<Analysis, 'hook_type' | 'tempo' | 'structure' | 'conversion_action' | 'conclusion'>) {
  const form = analysisForm.value
  for (const key of ['hook_type', 'tempo', 'structure', 'conversion_action', 'conclusion'] as const) {
    if (!form[key].trim()) form[key] = key === 'structure' ? fields.structure.join('\n') : fields[key]
  }
  assisted.value = true
}

function saveAnalysis() {
  if (!selected.value) return
  const id = selected.value.id
  void run(async () => {
    const form = analysisForm.value
    const structure = form.structure.split('\n').map(step => step.trim()).filter(Boolean)
    await request(`/benchmark/videos/${id}/analyses`, write('POST', { ...form, structure }, props.session.csrf_token))
    if (assisted.value) {
      assisted.value = false
      analysisForm.value = { target_ip_id: '', hook_type: '', structure: '', tempo: '', conversion_action: '', conclusion: '' }
    }
    await readAnalyses()
    notice.value = '拆解已保存，可以转为选题。'
    analysisHeading.value?.focus()
  })
}

function startTopic(analysis: Analysis) {
  topicFrom.value = analysis.id
  topicForm.value = { title: '', description: analysis.conclusion }
  requestAnimationFrame(() => document.getElementById('new-topic-title')?.focus())
}

function saveTopic() {
  void run(async () => {
    const row = await request<{ id: string }>(`/benchmark/analyses/${topicFrom.value}/topics`, write(
      'POST', { title: topicForm.value.title, description: topicForm.value.description.trim() || null }, props.session.csrf_token,
    ))
    location.assign('/topics#topic-' + row.id)
  })
}

function updateStatus(event: Event, topic: Topic) {
  const control = event.target as HTMLSelectElement
  const status = control.value as Status
  control.value = topic.status
  void run(async () => {
    await request(`/topics/${topic.id}/status`, write('PUT', { status }, props.session.csrf_token))
    topic.status = status
    await loadTopics()
    notice.value = '选题状态已更新。'
  })
}

function showAdopted(id: string) {
  void run(async () => {
    topicSearch.value = topicStatus.value = topicIp.value = ''
    await loadTopics()
    notice.value = '已加入待写选题，可生成脚本建议。'
    history.replaceState(null, '', '/topics#topic-' + id)
    requestAnimationFrame(() => document.getElementById('topic-' + id)?.focus())
  })
}

function demoTopic() {
  if (!window.confirm('在演练 IP 1 下创建模拟对标、拆解与防水选题？重复操作只打开原样例。')) return
  void run(async () => {
    const row = await request<{id:string}>('/topics/assistant-demo',
      write('POST', {confirmed:true}, props.session.csrf_token))
    topicSearch.value = topicStatus.value = topicIp.value = ''
    await loadTopics()
    requestAnimationFrame(() => document.getElementById('topic-' + row.id)?.focus())
  })
}

function openDraft(topic: Topic) {
  void run(async () => {
    const row = await request<{ id: string }>(`/topics/${topic.id}/script`, write('POST', undefined, props.session.csrf_token))
    location.assign('/scripts/' + row.id)
  })
}

function importData(mode: 'mock' | 'manual') {
  void run(async () => {
    const data: unknown = mode === 'manual' ? JSON.parse(importInput.value) : undefined
    const counts = await request<ImportResult>('/benchmark/import', write('POST', { source: mode, data }, props.session.csrf_token))
    source.value = mode
    accountId.value = ''
    query.value = ''
    await loadCatalog(0)
    notice.value = `导入完成，新增 ${counts.accounts_created} 个账号、${counts.videos_created} 条视频，已存在 ${counts.accounts_skipped + counts.videos_skipped} 条。`
  })
}

onMounted(() => run(async () => {
  if (props.view === 'topics') {
    await loadTopics()
    if (location.hash.startsWith('#topic-')) {
      requestAnimationFrame(() => document.getElementById(location.hash.slice(1))?.focus())
    }
  } else {
    await loadCatalog(0)
    if (location.hash.startsWith('#video-')) {
      const response = await request<{ item: Video }>('/benchmark/videos/' + encodeURIComponent(location.hash.slice(7)))
      selected.value = response.item
      await readAnalyses()
      const source = new URLSearchParams(location.search).get('analysis')
      requestAnimationFrame(() => (document.getElementById('analysis-' + source) || analysisHeading.value)?.focus())
    }
  }
}))
</script>

<template>
  <section class="operations-workspace" :aria-busy="busy">
    <header class="page-title">
      <h1>{{ view === 'benchmark' ? '对标库' : '选题池' }}</h1>
      <p>{{ view === 'benchmark' ? '查看对标账号和视频，记录可迁移的内容结构。' : '把拆解结论转成原创脚本，跟踪选题状态。' }}</p>
    </header>
    <nav class="operations-tabs" aria-label="对标与选题">
      <a href="/benchmark" :aria-current="view === 'benchmark' ? 'page' : undefined">对标库</a>
      <a href="/topics" :aria-current="view === 'topics' ? 'page' : undefined">选题池</a>
    </nav>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="notice" class="inline-message success" role="status">{{ notice }}</p>
    <p v-if="busy && !initialized" role="status">正在加载…</p>
    <button v-if="!initialized && error" class="button secondary" type="button"
      @click="run(() => view === 'topics' ? loadTopics() : loadCatalog(0))">重新加载</button>

    <template v-if="view === 'benchmark'">
      <div v-if="canImport" class="operations-actions">
        <button v-if="isMock" type="button" class="button secondary" :disabled="busy" @click="importData('mock')">载入模拟竞品</button>
        <button type="button" class="button secondary" :aria-expanded="showImport" aria-controls="benchmark-import"
          @click="showImport = !showImport">人工 JSON 导入</button>
      </div>
      <form v-if="showImport" id="benchmark-import" class="operations-form" @submit.prevent="importData('manual')">
        <label>竞品 JSON<textarea v-model="importInput" required rows="5" placeholder='{"accounts": [], "videos": []}'></textarea></label>
        <div class="operations-actions"><button class="button primary" :disabled="busy">导入数据</button></div>
      </form>
      <form class="operations-filters" @submit.prevent="run(() => loadCatalog(0))">
        <label>账号名或链接<input v-model="query" maxlength="180" type="search"></label>
        <label>来源<select v-model="source" :disabled="busy" @change="filterSource">
          <option value="">全部来源</option>
          <option v-for="(name, key) in (isMock ? sourceNames : { manual: sourceNames.manual })" :key="key" :value="key">{{ name }}</option>
        </select></label>
        <label>对标账号<select v-model="accountId">
          <option value="">全部账号</option>
          <option v-for="row in catalog?.accounts" :key="row.id" :value="row.id">{{ row.name }} · {{ sourceNames[row.source] }}</option>
        </select></label>
        <button class="button primary" :disabled="busy">筛选视频</button>
      </form>
      <dl v-if="currentAccount" class="operations-metrics">
        <div><dt>平台</dt><dd>{{ currentAccount.platform }}</dd></div>
        <div><dt>粉丝</dt><dd>{{ currentAccount.follower_count ?? '未提供' }}</dd></div>
        <div><dt>内容方向</dt><dd>{{ currentAccount.direction || '未提供' }}</dd></div>
        <div><dt>借鉴点</dt><dd>{{ currentAccount.notes || '未提供' }}</dd></div>
      </dl>
      <section v-if="selected" class="operations-detail" aria-labelledby="analysis-title">
        <div class="operations-heading">
          <h2 id="analysis-title" ref="analysisHeading" tabindex="-1">视频拆解</h2>
          <button class="button secondary" type="button" @click="selected = undefined">关闭拆解</button>
        </div>
        <p>{{ selected.account_name }} · {{ sourceNames[selected.source] }} · {{ chinaTime(selected.collected_at) }}</p>
        <p><a :href="selected.url" target="_blank" rel="noopener noreferrer">打开原视频（新标签页）</a></p>
        <button v-if="!analysisReady && error" class="button secondary" type="button" @click="run(readAnalyses)">重新加载拆解</button>
        <p v-if="analysisReady && !analyses.length">这个视频还没有可查看的拆解。</p>
        <article v-for="record in analyses" :key="record.id" :id="'analysis-' + record.id" tabindex="-1" class="operations-row">
          <div class="operations-heading">
            <h3>{{ record.hook_type }} · {{ ips.find(ip => ip.id === record.target_ip_id)?.canonical_name }}</h3>
            <button v-if="canEdit(record.target_ip_id)" type="button" class="button secondary" :disabled="busy" @click="startTopic(record)">转为选题</button>
          </div>
          <ol><li v-for="(step, index) in record.structure" :key="index">{{ step }}</li></ol>
          <p>叙事节奏　{{ record.tempo }}</p><p>转化动作　{{ record.conversion_action }}</p><p>拆解结论　{{ record.conclusion }}</p>
          <form v-if="topicFrom === record.id" class="operations-form" @submit.prevent="saveTopic">
            <label>选题标题<input id="new-topic-title" v-model="topicForm.title" required maxlength="255"></label>
            <label>选题说明<textarea v-model="topicForm.description" maxlength="1000" rows="3"></textarea></label>
            <div class="operations-actions">
              <button class="button primary" :disabled="busy">保存选题</button>
              <button class="button secondary" type="button" @click="topicFrom = ''">取消</button>
            </div>
          </form>
        </article>
        <form v-if="analysisReady && writableIps.length" class="operations-form operations-detail" @submit.prevent="saveAnalysis">
          <h3>新增拆解</h3>
          <div class="operations-filters">
            <label>目标 IP<select v-model="analysisForm.target_ip_id" :disabled="assisted || busy" required>
              <option value="" disabled>选择 IP</option>
              <option v-for="ip in writableIps" :key="ip.id" :value="ip.id">{{ ip.canonical_name }}</option>
            </select></label>
          </div>
          <TranscriptPreview v-if="aiPreviewEnabled && analysisForm.target_ip_id && !assisted"
            :key="selected.id + analysisForm.target_ip_id" :video="selected.id" :ip="analysisForm.target_ip_id"
            :csrf="session.csrf_token" :disabled="busy" @fill="fillAnalysis" @session-expired="emit('sessionExpired')" />
          <p v-if="assisted" role="status">已保留手写内容，请核对下方拆解。尚未保存，目标 IP 已锁定。</p>
          <div class="operations-filters">
            <label>开头钩子<input v-model="analysisForm.hook_type" required maxlength="80"></label>
            <label>叙事节奏<input v-model="analysisForm.tempo" required maxlength="1000"></label>
            <label>转化动作<input v-model="analysisForm.conversion_action" required maxlength="1000"></label>
          </div>
          <label>结构分段（每行一段）<textarea v-model="analysisForm.structure" rows="3" required maxlength="4000"></textarea></label>
          <label>拆解结论<textarea v-model="analysisForm.conclusion" rows="3" required maxlength="1000"></textarea></label>
          <div class="operations-actions"><button class="button primary" :disabled="busy">保存拆解</button></div>
        </form>
      </section>
      <section v-if="catalog" aria-label="对标视频列表" class="operations-results">
        <p v-if="!catalog.videos.length">没有符合条件的对标视频。</p>
        <article v-for="video in catalog.videos" :key="video.id" class="operations-row operations-video">
          <div>
            <h2>{{ video.account_name }}</h2>
            <p>{{ video.platform }} · {{ sourceNames[video.source] }} · {{ chinaTime(video.collected_at) }}</p>
            <a :href="video.url" target="_blank" rel="noopener noreferrer">打开原视频（新标签页）</a>
          </div>
          <dl class="operations-metrics">
            <div><dt>播放</dt><dd>{{ video.views ?? '未提供' }}</dd></div>
            <div><dt>点赞</dt><dd>{{ video.likes ?? '未提供' }}</dd></div>
            <div><dt>评论</dt><dd>{{ video.comments ?? '未提供' }}</dd></div>
          </dl>
          <button type="button" class="button secondary" :disabled="busy" @click="selectVideo(video)">查看拆解</button>
        </article>
        <div v-if="offset || catalog.has_more" class="operations-actions">
          <button type="button" class="button secondary" :disabled="busy || !offset" @click="run(() => loadCatalog(offset - 20))">上一页</button>
          <span>第 {{ offset / 20 + 1 }} 页</span>
          <button type="button" class="button secondary" :disabled="busy || !catalog.has_more" @click="run(() => loadCatalog(offset + 20))">下一页</button>
        </div>
      </section>
    </template>

    <template v-else>
      <form class="operations-filters" @submit.prevent="run(loadTopics)">
        <label>目标 IP<select v-model="topicIp">
          <option value="">全部可见 IP</option>
          <option v-for="ip in ips" :key="ip.id" :value="ip.id">{{ ip.canonical_name }}</option>
        </select></label>
        <label>查找当前列表<input type="search" placeholder="标题、说明或 IP" v-model="topicSearch"></label>
        <label>选题状态<select v-model="topicStatus">
          <option value="">全部状态</option>
          <option v-for="(text, status) in topicStatuses" :key="status" :value="status">{{ text }}</option>
        </select></label>
        <button class="button primary" :disabled="busy">筛选选题</button>
      </form>
      <div v-if="aiPreviewEnabled" class="operations-heading">
        <p>V3 · 脚本助手使用离线模板，采纳后可在脚本工坊编辑。</p>
        <button v-if="canImport" class="button secondary" :disabled="busy" @click="demoTopic">体验防水样例</button>
      </div>
      <CreativeStudio v-if="aiPreviewEnabled && writableIps.length" :ips="writableIps" :session="session"
        @session-expired="emit('sessionExpired')" />
      <ModelUsage v-if="aiPreviewEnabled && writableIps.length" ref="panel" :ips="writableIps" :session="session"
        @updated="run(loadTopics)" @session-expired="emit('sessionExpired')" />
      <TopicDiscovery v-if="aiPreviewEnabled && writableIps.length" :ips="writableIps" :initial-ip="topicIp" @adopted="showAdopted"
        :csrf="session.csrf_token" @session-expired="emit('sessionExpired')" />
      <section v-if="initialized" aria-label="选题列表" class="operations-results">
        <div class="topic-counts" role="status">
          <strong>当前 {{ visibleTopics.length }} 条</strong>
          <span v-for="(text, status) in topicStatuses" :key="status">{{ text }} {{ visibleTopics.filter(t => t.status === status).length }}</span>
          <button v-if="topicSearch" class="button subtle" @click="topicSearch = ''">清除查找</button>
        </div>
        <p v-if="!visibleTopics.length">没有符合条件的选题。请调整筛选，或从对标库的拆解转为选题。</p>
        <article v-for="topic in visibleTopics" :id="'topic-' + topic.id" :key="topic.id" class="operations-row operations-topic" tabindex="-1">
          <div>
            <h2>{{ topic.title }}</h2><p>{{ topic.ip_name }} · {{ topicStatuses[topic.status] }}</p>
            <p v-if="topic.description">{{ topic.description }}</p>
            <a :href="'/benchmark#video-' + topic.video_id">查看来源拆解</a>
          </div>
          <div class="operations-actions">
            <select v-if="canEdit(topic.target_ip_id)" :aria-label="'修改选题状态 ' + topic.title" :value="topic.status" :disabled="busy"
              @change="updateStatus($event, topic)">
              <option v-for="(text, status) in topicStatuses" :key="status" :value="status">{{ text }}</option>
            </select>
            <button v-if="canEdit(topic.target_ip_id) && !topic.scripts.length && topic.status !== 'discarded'" type="button"
              class="button primary" :disabled="busy" @click="openDraft(topic)">创建脚本草稿</button>
            <a v-for="script in topic.scripts" :key="script.id" :href="'/scripts/' + script.id">{{ script.title }}</a>
          </div>
          <TopicSuggestion v-if="aiPreviewEnabled && canEdit(topic.target_ip_id) && topic.status !== 'discarded'"
            :model-enabled="modelIps.includes(topic.target_ip_id)" @usage="panel?.refreshUsage()"
            :topic-id="topic.id" :csrf="session.csrf_token" :disabled="busy" :linked="!!topic.scripts.length"
            @session-expired="emit('sessionExpired')" />
        </article>
      </section>
    </template>
  </section>
</template>
