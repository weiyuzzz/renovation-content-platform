<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  ApiError, errorMessage, statusNames, workspace,
  type Account, type Profile, type ProfileInput, type ProfileStatus, type Session,
} from '../api/workspace'

type Editor = Omit<Account, 'role'>
type FilterStatus = 'all' | ProfileStatus
type PanelMode = 'view' | 'edit' | 'create'
const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const items = ref<Profile[]>([])
const editors = ref<Editor[]>([])
const loading = ref(true)
const failure = ref('')
const notice = ref('')
const search = ref('')
const status = ref<FilterStatus>('all')
const statuses = Object.keys(statusNames) as ProfileStatus[]
const canEdit = computed(() => Boolean(props.session.user.roles.operator))
const filters = computed(() => [
  { key: 'all' as const, label: '全部', count: items.value.length },
  ...statuses.map(key => ({ key, label: statusNames[key], count: items.value.filter(item => item.status === key).length })),
])
const results = computed(() => {
  const query = search.value.trim().toLowerCase()
  return items.value.filter(item =>
    (status.value === 'all' || item.status === status.value) &&
    (!query || [item.canonical_name, item.owner_name, item.douyin_handle].some(value => value?.toLowerCase().includes(query))),
  )
})

const dialog = ref<HTMLDialogElement>()
const selected = ref<Profile | null>(null)
const panelMode = ref<PanelMode>('view')
const panelLoading = ref(false)
const panelError = ref('')
const saving = ref(false)
let detailRequest: AbortController | undefined
let originFocus: HTMLElement | null = null
const initialProfileId = new URL(location.href).searchParams.get('ip')
const form = ref({
  canonical_name: '', positioning: '', voice: '', audience: '', avoidTopics: '', mustTopics: '',
  owner_id: '', status: 'active' as ProfileStatus, weekly_minimum: null as number | null, douyin_handle: '',
})

function handleError(error: unknown, target: typeof failure) {
  if (error instanceof ApiError && error.status === 401) emit('sessionExpired')
  else target.value = errorMessage(error)
}

async function load() {
  loading.value = true
  failure.value = ''
  try {
    const data = await workspace.profiles()
    items.value = data.items
    editors.value = data.editors
  } catch (error) {
    handleError(error, failure)
  } finally {
    loading.value = false
  }
}

function setUrl(id?: string) {
  const url = new URL(location.href)
  if (id) url.searchParams.set('ip', id)
  else url.searchParams.delete('ip')
  history.replaceState(null, '', url)
}

function setForm(profile?: Profile) {
  form.value = {
    canonical_name: profile?.canonical_name ?? '',
    positioning: profile?.positioning ?? '',
    voice: profile?.voice ?? '',
    audience: profile?.audience ?? '',
    avoidTopics: profile?.avoid_topics.join('\n') ?? '',
    mustTopics: profile?.must_topics.join('\n') ?? '',
    owner_id: profile?.owner_id ?? '',
    status: profile?.status ?? 'active',
    weekly_minimum: profile?.weekly_minimum ?? null,
    douyin_handle: profile?.douyin_handle ?? '',
  }
}

function showPanel() {
  originFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialog.value?.showModal()
}

async function openProfile(id: string) {
  selected.value = null
  notice.value = ''
  panelMode.value = 'view'
  panelError.value = ''
  panelLoading.value = true
  setUrl(id)
  showPanel()
  detailRequest?.abort()
  const controller = new AbortController()
  detailRequest = controller
  try {
    selected.value = await workspace.profile(id, controller.signal)
  } catch (error) {
    if (!controller.signal.aborted) handleError(error, panelError)
  } finally {
    if (detailRequest === controller) panelLoading.value = false
  }
}

function createProfile() {
  selected.value = null
  notice.value = ''
  panelError.value = ''
  panelLoading.value = false
  panelMode.value = 'create'
  setForm()
  showPanel()
  nextTick(() => document.querySelector<HTMLElement>('#profile-name')?.focus())
}

function editProfile() {
  if (!selected.value) return
  panelMode.value = 'edit'
  notice.value = ''
  panelError.value = ''
  setForm(selected.value)
  nextTick(() => document.querySelector<HTMLElement>('#profile-name')?.focus())
}

function closePanel() {
  if (!saving.value) dialog.value?.close()
}

function onClosed() {
  detailRequest?.abort()
  detailRequest = undefined
  setUrl()
  if (originFocus?.isConnected) originFocus.focus()
}

function topicLines(value: string) {
  return value.split('\n').map(item => item.trim()).filter(Boolean)
}

async function saveProfile() {
  if (saving.value) return
  saving.value = true
  panelError.value = ''
  const fields = form.value
  const payload: ProfileInput = {
    canonical_name: fields.canonical_name.trim(),
    positioning: fields.positioning.trim(),
    voice: fields.voice.trim(),
    audience: fields.audience.trim(),
    avoid_topics: topicLines(fields.avoidTopics),
    must_topics: topicLines(fields.mustTopics),
    owner_id: fields.owner_id || null,
    status: fields.status,
    weekly_minimum: typeof fields.weekly_minimum === 'number' ? fields.weekly_minimum : null,
    douyin_handle: fields.douyin_handle.trim().replace(/^@/, '') || null,
  }
  const creating = panelMode.value === 'create'
  try {
    const profile = await workspace.save(payload, props.session.csrf_token, creating ? undefined : selected.value?.id)
    selected.value = profile
    panelMode.value = 'view'
    setUrl(profile.id)
    notice.value = creating ? 'IP 档案已创建。' : 'IP 档案已更新。'
    await load()
    await nextTick()
    dialog.value?.querySelector<HTMLElement>('.panel-close')?.focus()
  } catch (error) {
    handleError(error, panelError)
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await load()
  if (initialProfileId && !failure.value) void openProfile(initialProfileId)
})
onBeforeUnmount(() => detailRequest?.abort())
</script>

<template>
  <section class="directory" aria-labelledby="directory-title">
    <header class="directory-heading">
      <div>
        <h1 id="directory-title">IP 档案</h1>
        <p class="page-description">管理矩阵账号的人设、负责人与发布安排。</p>
      </div>
      <button v-if="canEdit" class="button primary" type="button" @click="createProfile">新建档案</button>
    </header>

    <div class="directory-surface">
      <div class="directory-toolbar">
        <div class="status-filters" role="group" aria-label="按状态筛选">
          <button v-for="filter in filters" :key="filter.key" type="button" class="filter-button"
                  :aria-pressed="status === filter.key" @click="status = filter.key">
            {{ filter.label }}<span>{{ filter.count }}</span>
          </button>
        </div>
        <div class="profile-search">
          <label for="ip-search" class="sr-only">搜索 IP、负责人或抖音号</label>
          <input id="ip-search" type="search" v-model="search" placeholder="搜索 IP、负责人或抖音号">
        </div>
      </div>

      <div v-if="loading" class="table-state" role="status">正在读取 IP 档案…</div>
      <div v-else-if="failure" class="table-state">
        <p role="alert">{{ failure }}</p>
        <button type="button" class="button secondary" @click="load">重试</button>
      </div>
      <div v-else-if="!results.length" class="table-state">
        <h2>没有匹配的档案</h2>
        <p>{{ search || status !== 'all' ? '可以更换关键词或清除筛选。' : '当前账号没有可查看的 IP 档案。' }}</p>
        <button v-if="search || status !== 'all'" type="button" class="button secondary"
                @click="search = ''; status = 'all'">清除筛选</button>
      </div>
      <template v-else>
        <table class="profile-table">
          <caption class="sr-only">IP 档案列表</caption>
          <thead>
            <tr><th scope="col">IP 标准名称</th><th scope="col">状态</th><th scope="col">负责编导</th>
              <th scope="col">抖音账号</th><th scope="col">周发布下限</th><th scope="col"><span class="sr-only">操作</span></th></tr>
          </thead>
          <tbody>
            <tr v-for="item in results" :key="item.id">
              <td><div class="profile-title"><strong>{{ item.canonical_name }}</strong><span>{{ item.positioning }}</span></div></td>
              <td><span class="status" :data-status="item.status">{{ statusNames[item.status] }}</span></td>
              <td>{{ item.owner_name || '待分配' }}</td>
              <td class="account-id">{{ item.douyin_handle ? '@' + item.douyin_handle : '待绑定' }}</td>
              <td class="weekly-value">{{ item.weekly_minimum === null ? '未设置' : item.weekly_minimum + ' 条' }}</td>
              <td><button type="button" class="button link" :aria-label="'查看档案 ' + item.canonical_name"
                          @click="openProfile(item.id)">查看档案</button></td>
            </tr>
          </tbody>
        </table>
        <ul class="profile-list" aria-label="IP 档案列表">
          <li v-for="item in results" :key="item.id">
            <button type="button" class="profile-list-entry" :aria-label="'查看档案 ' + item.canonical_name" @click="openProfile(item.id)">
              <span class="profile-list-heading"><strong>{{ item.canonical_name }}</strong>
                <span class="status" :data-status="item.status">{{ statusNames[item.status] }}</span></span>
              <span class="mobile-positioning">{{ item.positioning }}</span>
              <span class="mobile-row-footer">
                <span class="mobile-meta">{{ item.owner_name || '待分配' }} <span aria-hidden="true">·</span>
                  {{ item.douyin_handle ? '@' + item.douyin_handle : '待绑定抖音' }}</span>
                <span class="mobile-action" aria-hidden="true">查看档案</span>
              </span>
            </button>
          </li>
        </ul>
      </template>
      <footer v-if="!loading && !failure" class="directory-footer" aria-live="polite">
        显示 {{ results.length }} 个档案
      </footer>
    </div>

    <dialog ref="dialog" class="profile-panel" aria-labelledby="panel-title" @close="onClosed"
            @cancel="event => { if (saving) event.preventDefault() }">
      <header class="panel-heading">
        <h2 id="panel-title">{{ panelMode === 'create' ? '新建 IP 档案' : panelMode === 'edit' ? '编辑 IP 档案' : '档案详情' }}</h2>
        <button type="button" class="button subtle panel-close" :disabled="saving" autofocus @click="closePanel">关闭</button>
      </header>

      <div v-if="panelMode === 'view'" class="panel-content">
        <p v-if="panelLoading" role="status">正在读取档案…</p>
        <p v-if="panelError" role="alert" class="inline-message error">{{ panelError }}</p>
        <template v-if="selected">
          <p v-if="notice" role="status" class="inline-message success">{{ notice }}</p>
          <div class="detail-intro">
            <span class="status" :data-status="selected.status">{{ statusNames[selected.status] }}</span>
            <h3>{{ selected.canonical_name }}</h3>
            <p>{{ selected.positioning }}</p>
          </div>
          <dl class="detail-facts">
            <div><dt>负责编导</dt><dd>{{ selected.owner_name || '待分配' }}</dd></div>
            <div><dt>抖音账号</dt><dd>{{ selected.douyin_handle ? '@' + selected.douyin_handle : '待绑定' }}</dd></div>
            <div><dt>脚本总数</dt><dd>{{ selected.script_count }} 条</dd></div>
            <div><dt>已发布成片</dt><dd>{{ selected.published_count }} 条</dd></div>
            <div><dt>周发布下限</dt><dd>{{ selected.weekly_minimum === null ? '未设置' : selected.weekly_minimum + ' 条' }}</dd></div>
          </dl>
          <section class="persona">
            <h3>人设风格</h3>
            <dl>
              <div><dt>说话风格</dt><dd>{{ selected.voice }}</dd></div>
              <div><dt>目标受众</dt><dd>{{ selected.audience }}</dd></div>
              <div><dt>必谈话题</dt><dd>{{ selected.must_topics.join('、') || '未设置' }}</dd></div>
              <div><dt>禁谈话题</dt><dd>{{ selected.avoid_topics.join('、') || '未设置' }}</dd></div>
            </dl>
          </section>
        </template>
      </div>
      <footer v-if="panelMode === 'view' && canEdit && selected" class="panel-footer">
        <button type="button" class="button primary" @click="editProfile">编辑档案</button>
      </footer>

      <form v-if="panelMode !== 'view'" class="panel-form" @submit.prevent="saveProfile">
        <div class="panel-content form-fields">
          <p v-if="panelError" role="alert" class="inline-message error">{{ panelError }}</p>
          <label class="wide" for="profile-name">标准名称<input id="profile-name" v-model.trim="form.canonical_name" required maxlength="100"></label>
          <label class="wide">人设定位<input v-model.trim="form.positioning" required maxlength="300"></label>
          <label>负责编导<select v-model="form.owner_id"><option value="">待分配</option>
            <option v-for="editor in editors" :key="editor.id" :value="editor.id">{{ editor.display_name }}</option></select></label>
          <label>档案状态<select v-model="form.status"><option v-for="key in statuses" :key="key" :value="key">{{ statusNames[key] }}</option></select></label>
          <label>抖音账号<input v-model.trim="form.douyin_handle" maxlength="150"></label>
          <label>周发布下限<input v-model.number="form.weekly_minimum" type="number" min="0" max="365"></label>
          <label class="wide">说话风格<input v-model.trim="form.voice" required maxlength="300"></label>
          <label class="wide">目标受众<input v-model.trim="form.audience" required maxlength="300"></label>
          <p class="wide field-hint" id="topics-hint">话题每行填写一项。</p>
          <label>必谈话题<textarea v-model="form.mustTopics" rows="3" aria-describedby="topics-hint"></textarea></label>
          <label>禁谈话题<textarea v-model="form.avoidTopics" rows="3" aria-describedby="topics-hint"></textarea></label>
        </div>
        <footer class="panel-footer">
          <button type="button" class="button secondary" :disabled="saving"
                  @click="panelMode === 'create' ? closePanel() : (panelMode = 'view')">取消</button>
          <button type="submit" class="button primary" :disabled="saving">{{ saving ? '保存中…' : '保存档案' }}</button>
        </footer>
      </form>
    </dialog>
  </section>
</template>
