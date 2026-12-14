<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  archiveMaterial, assetTags, batchMaterialTags, fileType, getMaterialReferences, listMaterials,
  materialKinds, multipartMaterial, saveMaterialTags, uploadMaterial,
  type Material, type MaterialKind, type MaterialPage, type MaterialUsage,
} from '../api/materials'
import { ApiError, errorMessage, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const mayUpload = computed(() => Boolean(props.session.user.roles.operator))
const records = ref<MaterialPage>({ items: [], total: 0, ips: [], multipart: false })
const filters = ref({ ip: '', kind: '' as MaterialKind | '', q: '', tagText: '' })
const applied = ref({ ...filters.value })
const page = ref(1)
const pages = computed(() => Math.max(1, Math.ceil(records.value.total / 12)))
const loading = ref(true)
const error = ref('')
const notice = ref('')
const recent = ref('')
const uploadOpen = ref(false)
const busy = ref(false)
const uploadError = ref('')
const entry = ref({ ip_id: '', kind: 'image' as MaterialKind, tagText: '' })
const file = ref<File>()
const editing = ref('')
const editText = ref('')
const tagError = ref('')
const archived = ref(false)
const selected = ref<string[]>([])
const bulkOpen = ref(false)
const bulkText = ref('')
const referenceKey = ref('')
const referenceError = ref('')
const referenceItems = ref<MaterialUsage[]>()
const actionError = ref('')
const actionKey = ref('')
const paused = ref(false)
const progress = ref({ phase: 'checking', completed: 0, size: 0 })
const progressPercent = computed(() => progress.value.size ? Math.floor(100 * progress.value.completed / progress.value.size) : 0)
let currentUpload: AbortController | undefined
let generation = 0

function authMessage(failure: unknown) {
  if (failure instanceof ApiError && failure.status === 401) {
    emit('sessionExpired')
    return ''
  }
  return errorMessage(failure)
}
async function load(target = 1) {
  const current = ++generation
  loading.value = true
  error.value = ''
  const { tagText, ...filter } = applied.value
  try {
    const result = await listMaterials({ ...filter, tags: assetTags(tagText), page: target, archived: archived.value })
    if (current === generation) {
      records.value = result
      page.value = target
      selected.value = []
      bulkOpen.value = false
      referenceKey.value = ''
    }
  } catch (failure) {
    if (current === generation) error.value = authMessage(failure)
  } finally {
    if (current === generation) loading.value = false
  }
}
async function search() {
  actionError.value = ''
  applied.value = { ...filters.value }
  editing.value = ''
  notice.value = ''
  await load()
}
function openUpload() {
  entry.value = { ip_id: filters.value.ip || records.value.ips[0]?.id || '', kind: 'image', tagText: '' }
  uploadError.value = ''
  paused.value = false
  file.value = undefined
  uploadOpen.value = !uploadOpen.value
}
function pickFile(event: Event) {
  paused.value = false
  file.value = (event.target as HTMLInputElement).files?.[0]
}
function tagsValid(tags: string[]) {
  return tags.length <= 12 && tags.every(tag => tag.length <= 50)
}
async function upload() {
  if (!file.value || busy.value) return
  const candidate = file.value
  const mime = fileType(candidate)
  const tags = assetTags(entry.value.tagText)
  if (!mime || (entry.value.kind === 'video') !== (mime === 'video/mp4')) {
    uploadError.value = '请选择与素材类型对应的文件。视频支持 MP4，图片和封面支持 JPEG、PNG、WebP。'
    return
  }
  if (!candidate.size || candidate.size > 2 * 1024 ** 3 || !tagsValid(tags)) {
    uploadError.value = '请选择非空文件，大小不超过 2 GB。标签最多 12 个，每个最多 50 字。'
    return
  }
  busy.value = true
  uploadError.value = ''
  try {
    const metadata = { ip_id: entry.value.ip_id, kind: entry.value.kind, tags }
    const csrf = props.session.csrf_token
    const controller = new AbortController()
    currentUpload = controller
    progress.value = { phase: 'checking', completed: 0, size: candidate.size }
    paused.value = false
    const item = records.value.multipart
      ? await multipartMaterial(candidate, metadata, csrf, controller.signal, value => { progress.value = value })
      : await uploadMaterial(candidate, metadata, csrf)
    uploadOpen.value = false
    archived.value = false
    recent.value = item.id
    filters.value = { ip: entry.value.ip_id, kind: '', q: '', tagText: '' }
    await search()
    notice.value = '素材已上传，缩略图已生成。'
  } catch (failure) {
    if (currentUpload?.signal.aborted) paused.value = true
    else {
      uploadError.value = authMessage(failure)
      paused.value = records.value.multipart
    }
  } finally {
    busy.value = false
    currentUpload = undefined
  }
}
function startTags(material: Material) {
  editing.value = material.id
  editText.value = material.tags.join('，')
  tagError.value = ''
}
async function retag(material: Material) {
  const tags = assetTags(editText.value)
  if (!tagsValid(tags)) {
    tagError.value = '标签最多 12 个，每个最多 50 字。'
    return
  }
  busy.value = true
  tagError.value = ''
  try {
    await saveMaterialTags(material.id, tags, props.session.csrf_token)
    editing.value = ''
    await load()
    notice.value = '标签已保存。'
  } catch (failure) { tagError.value = authMessage(failure) }
  finally { busy.value = false }
}
const ipName = (id: string) => records.value.ips.find(ip => ip.id === id)?.canonical_name ?? ''
const unavailable = (state: string) => state === 'failed' ? '处理未成功' : '仅有测试记录'
async function changeArchiveView() {
  archived.value = !archived.value
  notice.value = ''
  actionError.value = ''
  actionKey.value = ''
  await load()
}
function toggleSelected(id: string) {
  selected.value = selected.value.includes(id) ? selected.value.filter(key => key !== id) : [...selected.value, id]
}
async function addBulkTags() {
  actionKey.value = ''
  const tags = assetTags(bulkText.value)
  if (!tags.length || !tagsValid(tags)) {
    actionError.value = '请输入 1 到 12 个标签，每个最多 50 字。'
    return
  }
  actionError.value = ''
  busy.value = true
  try {
    const result = await batchMaterialTags(selected.value, tags, props.session.csrf_token)
    bulkText.value = ''
    await load(page.value)
    notice.value = '已为 ' + result.updated + ' 个素材追加标签。'
  } catch (failure) { actionError.value = authMessage(failure) }
  finally { busy.value = false }
}
async function changeArchive(item: Material) {
  actionKey.value = item.id
  actionError.value = ''
  notice.value = ''
  busy.value = true
  try {
    await archiveMaterial(item.id, !item.archived, props.session.csrf_token)
    const next = records.value.items.length === 1 && page.value > 1 ? page.value - 1 : page.value
    await load(next)
    notice.value = item.archived ? '素材已恢复。' : '素材已归档。'
  } catch (failure) { actionError.value = authMessage(failure) }
  finally { busy.value = false }
}
async function showReferences(item: Material) {
  if (referenceKey.value === item.id) {
    referenceKey.value = ''
    return
  }
  referenceKey.value = item.id
  referenceItems.value = undefined
  referenceError.value = ''
  try {
    const result = await getMaterialReferences(item.id)
    if (referenceKey.value === item.id) referenceItems.value = result.items
  } catch (failure) {
    if (referenceKey.value === item.id) referenceError.value = authMessage(failure)
  }
}
onMounted(() => load())
onUnmounted(() => currentUpload?.abort())
</script>

<template>
  <section class="content-area asset-library" aria-labelledby="materials-title">
    <header class="directory-heading">
      <div><h1 id="materials-title">素材库</h1><p class="page-description">按 IP 管理视频、图片和封面，按引用脚本数从高到低排列。</p></div>
      <button v-if="mayUpload" type="button" class="button primary" :disabled="loading || busy || !records.ips.length"
              :aria-expanded="uploadOpen" @click="openUpload">上传素材</button>
    </header>
    <p v-if="notice" role="status" class="inline-message success editor-feedback">{{ notice }}</p>
    <form v-if="uploadOpen" class="directory-surface asset-upload" aria-labelledby="asset-upload-title" @submit.prevent="upload">
      <h2 id="asset-upload-title">上传素材</h2>
      <p class="page-description asset-wide">视频 MP4，图片与封面 JPEG、PNG、WebP。单文件最多 2 GB。<template v-if="records.multipart">中断后可重新选择原文件续传。</template></p>
      <div class="asset-control">
        <label for="asset-upload-ip">归属 IP</label>
        <select id="asset-upload-ip" v-model="entry.ip_id" required :disabled="busy">
          <option value="">选择 IP</option><option v-for="ip in records.ips" :key="ip.id" :value="ip.id">{{ ip.canonical_name }}</option>
        </select>
      </div>
      <div class="asset-control">
        <label for="asset-upload-kind">上传类型</label>
        <select id="asset-upload-kind" v-model="entry.kind" :disabled="busy">
          <option v-for="(name, kind) in materialKinds" :key="kind" :value="kind">{{ name }}</option>
        </select>
      </div>
      <label>素材文件<input type="file" required :disabled="busy"
        :accept="entry.kind === 'video' ? '.mp4' : '.jpg,.jpeg,.png,.webp'" @change="pickFile"></label>
      <label>标签<input v-model="entry.tagText" :disabled="busy" maxlength="650" placeholder="用逗号分隔"></label>
      <p v-if="uploadError" class="inline-message error asset-wide" role="alert">{{ uploadError }}</p>
      <div v-if="busy && records.multipart" class="asset-wide asset-upload-progress">
        <p role="status">{{ progress.phase === 'checking' ? '正在核对文件' : progress.phase === 'processing' ? '正在合并并生成缩略图' : '已上传 ' + progressPercent + '%' }}</p>
        <progress v-if="progress.phase !== 'processing'" :value="progress.completed" :max="progress.size" aria-label="当前上传步骤进度"></progress>
      </div>
      <p v-else-if="busy" class="asset-wide page-description" role="status">正在上传并生成缩略图…</p>
      <p v-else-if="paused" class="asset-wide page-description">可继续上传。刷新页面后重新选择原文件，也会保留已确认分片。</p>
      <div class="asset-wide asset-actions">
        <button type="button" class="button secondary" :disabled="busy" @click="uploadOpen = false">取消</button>
        <button v-if="records.multipart && busy && progress.phase !== 'processing'" class="button secondary" type="button"
                @click="currentUpload?.abort()">暂停上传</button>
        <button class="button primary" :disabled="busy" type="submit">{{ paused ? '继续上传' : '确认上传' }}</button>
      </div>
    </form>
    <div class="directory-surface">
      <form class="asset-filter" aria-label="筛选素材" @submit.prevent="search">
        <div class="asset-control asset-filter-ip">
          <label for="asset-filter-ip">所属 IP</label>
          <select id="asset-filter-ip" v-model="filters.ip">
            <option value="">全部可见 IP</option><option v-for="ip in records.ips" :key="ip.id" :value="ip.id">{{ ip.canonical_name }}</option>
          </select>
        </div>
        <div class="asset-control">
          <label for="asset-filter-kind">素材类型</label>
          <select id="asset-filter-kind" v-model="filters.kind">
            <option value="">全部类型</option><option v-for="(name, kind) in materialKinds" :key="kind" :value="kind">{{ name }}</option>
          </select>
        </div>
        <label>关键字<input v-model="filters.q" type="search" maxlength="120" placeholder="文件名或标签"></label>
        <label>组合标签<input v-model="filters.tagText" maxlength="650" placeholder="用逗号分隔"></label>
        <button type="submit" class="button secondary" :disabled="loading">查找素材</button>
      </form>
      <div class="asset-selection-bar">
        <button class="button secondary" type="button" :aria-pressed="archived" :disabled="busy || loading"
                @click="changeArchiveView">{{ archived ? '返回在用素材' : '查看已归档' }}</button>
        <button v-if="mayUpload && !archived && selected.length" class="button secondary" type="button"
                :aria-expanded="bulkOpen" :disabled="busy" @click="bulkOpen = !bulkOpen">批量打标（{{ selected.length }}）</button>
      </div>
      <p v-if="actionError && !actionKey" class="inline-message error" role="alert">{{ actionError }}</p>
      <form v-if="bulkOpen" class="asset-bulk-form" @submit.prevent="addBulkTags">
        <label>追加标签<input v-model="bulkText" maxlength="650" placeholder="用逗号分隔"></label>
        <button class="button primary" type="submit" :disabled="busy">应用到已选素材</button>
      </form>
      <p v-if="loading" class="table-state" role="status">正在读取素材…</p>
      <div v-else-if="error" class="table-state"><p role="alert">{{ error }}</p>
        <button type="button" class="button secondary" @click="load(page)">重新加载</button></div>
      <p v-else-if="!records.items.length" class="table-state">没有符合条件的素材。</p>
      <ul v-else class="asset-list">
        <li v-for="material in records.items" :key="material.id" class="asset-row" :class="{ 'asset-row-selectable': mayUpload && !archived }" :data-new="material.id === recent">
          <label v-if="mayUpload && !archived" class="asset-check">
            <input type="checkbox" :checked="selected.includes(material.id)" :disabled="busy"
                   :aria-label="'选择 ' + material.filename" @change="toggleSelected(material.id)">
          </label>
          <a v-if="material.file_url && material.thumbnail_url" class="asset-preview" :href="material.file_url" target="_blank"
             rel="noopener" :aria-label="'预览 ' + material.filename">
            <img :src="material.thumbnail_url" alt="" loading="lazy" decoding="async">
          </a>
          <span v-else class="asset-preview asset-placeholder">{{ material.archived ? '已归档' : unavailable(material.state) }}</span>
          <div class="asset-info">
            <p class="asset-name">{{ material.filename }}</p>
            <p class="asset-meta">{{ materialKinds[material.kind] }} · {{ ipName(material.ip_id) }} · {{ material.references }} 个脚本引用</p>
            <ul v-if="material.tags.length" class="asset-tags" aria-label="素材标签">
              <li v-for="tag in material.tags" :key="tag">{{ tag }}</li>
            </ul>
            <p v-else class="asset-meta">未设置标签</p>
          </div>
          <div class="asset-row-actions">
            <button type="button" class="button secondary" :aria-expanded="referenceKey === material.id"
                    @click="showReferences(material)">查看引用</button>
            <button v-if="mayUpload && !material.archived && editing !== material.id" type="button" class="button secondary"
                    :disabled="busy" @click="startTags(material)">编辑标签</button>
            <button v-if="mayUpload" type="button" class="button secondary" :disabled="busy"
                    @click="changeArchive(material)">{{ material.archived ? '恢复' : '归档' }}</button>
          </div>
          <p v-if="actionError && actionKey === material.id" class="inline-message error asset-wide" role="alert">{{ actionError }}</p>
          <section v-if="referenceKey === material.id" class="asset-wide asset-references" :aria-label="'引用记录 ' + material.filename">
            <h3>引用记录</h3>
            <p v-if="referenceError" role="alert" class="inline-message error">{{ referenceError }}</p>
            <p v-else-if="!referenceItems" role="status" class="asset-meta">正在读取引用…</p>
            <p v-else-if="!referenceItems.length" class="asset-meta">未被脚本引用。</p>
            <ul v-else class="plain-list">
              <li v-for="item in referenceItems" :key="item.script_id + ':' + item.version_no">
                <a :href="'/scripts/' + item.script_id">{{ item.title }}</a>
                <span> · {{ item.version_no === null ? '草稿引用' : '版本 v' + item.version_no }}</span>
                <span v-if="item.usage_position"> · {{ item.usage_position }}</span>
              </li>
            </ul>
          </section>
          <form v-if="editing === material.id" class="asset-tag-edit asset-wide" @submit.prevent="retag(material)">
            <label>标签（用逗号分隔）<input v-model="editText" :disabled="busy" maxlength="650"></label>
            <p v-if="tagError" role="alert" class="inline-message error">{{ tagError }}</p>
            <div class="asset-actions">
              <button type="button" class="button secondary" :disabled="busy" @click="editing = ''">取消编辑</button>
              <button type="submit" class="button primary" :disabled="busy">保存标签</button>
            </div>
          </form>
        </li>
      </ul>
      <footer v-if="!loading && !error" class="directory-footer asset-footer">
        <span aria-live="polite">共 {{ records.total }} 条素材</span>
        <nav v-if="pages > 1" class="asset-actions" aria-label="素材分页">
          <button type="button" class="button secondary" :disabled="page === 1 || busy" @click="load(page - 1)">上一页</button>
          <span>{{ page }} / {{ pages }}</span>
          <button type="button" class="button secondary" :disabled="page === pages || busy" @click="load(page + 1)">下一页</button>
        </nav>
      </footer>
    </div>
  </section>
</template>
