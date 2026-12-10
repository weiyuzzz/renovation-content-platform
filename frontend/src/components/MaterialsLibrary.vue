<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  assetTags, fileType, listMaterials, materialKinds, saveMaterialTags, uploadMaterial,
  type Material, type MaterialKind, type MaterialPage,
} from '../api/materials'
import { ApiError, errorMessage, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const mayUpload = computed(() => Boolean(props.session.user.roles.operator))
const records = ref<MaterialPage>({ items: [], total: 0, ips: [] })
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
    const result = await listMaterials({ ...filter, tags: assetTags(tagText), page: target })
    if (current === generation) {
      records.value = result
      page.value = target
    }
  } catch (failure) {
    if (current === generation) error.value = authMessage(failure)
  } finally {
    if (current === generation) loading.value = false
  }
}
async function search() {
  applied.value = { ...filters.value }
  editing.value = ''
  notice.value = ''
  await load()
}
function openUpload() {
  entry.value = { ip_id: filters.value.ip || records.value.ips[0]?.id || '', kind: 'image', tagText: '' }
  uploadError.value = ''
  file.value = undefined
  uploadOpen.value = !uploadOpen.value
}
function pickFile(event: Event) {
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
    const item = await uploadMaterial(candidate, { ip_id: entry.value.ip_id, kind: entry.value.kind, tags }, props.session.csrf_token)
    uploadOpen.value = false
    recent.value = item.id
    filters.value = { ip: entry.value.ip_id, kind: '', q: '', tagText: '' }
    await search()
    notice.value = '素材已上传，缩略图已生成。'
  } catch (failure) { uploadError.value = authMessage(failure) }
  finally { busy.value = false }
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
onMounted(() => load())
</script>

<template>
  <section class="content-area asset-library" aria-labelledby="materials-title">
    <header class="directory-heading">
      <div><h1 id="materials-title">素材库</h1><p class="page-description">按 IP 管理视频、图片和封面，供脚本工坊引用。</p></div>
      <button v-if="mayUpload" type="button" class="button primary" :disabled="loading || busy || !records.ips.length"
              :aria-expanded="uploadOpen" @click="openUpload">上传素材</button>
    </header>
    <p v-if="notice" role="status" class="inline-message success editor-feedback">{{ notice }}</p>
    <form v-if="uploadOpen" class="directory-surface asset-upload" aria-labelledby="asset-upload-title" @submit.prevent="upload">
      <h2 id="asset-upload-title">上传素材</h2>
      <p class="page-description asset-wide">视频 MP4，图片与封面 JPEG、PNG、WebP。单文件最多 2 GB。</p>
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
      <p v-if="busy" class="asset-wide page-description" role="status">正在上传并生成缩略图…</p>
      <div class="asset-wide asset-actions">
        <button type="button" class="button secondary" :disabled="busy" @click="uploadOpen = false">取消</button>
        <button class="button primary" :disabled="busy" type="submit">确认上传</button>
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
      <p v-if="loading" class="table-state" role="status">正在读取素材…</p>
      <div v-else-if="error" class="table-state"><p role="alert">{{ error }}</p>
        <button type="button" class="button secondary" @click="load(page)">重新加载</button></div>
      <p v-else-if="!records.items.length" class="table-state">没有符合条件的素材。</p>
      <ul v-else class="asset-list">
        <li v-for="material in records.items" :key="material.id" class="asset-row" :data-new="material.id === recent">
          <a v-if="material.file_url && material.thumbnail_url" class="asset-preview" :href="material.file_url" target="_blank"
             rel="noopener" :aria-label="'预览 ' + material.filename">
            <img :src="material.thumbnail_url" alt="" loading="lazy" decoding="async">
          </a>
          <span v-else class="asset-preview asset-placeholder">{{ unavailable(material.state) }}</span>
          <div class="asset-info">
            <p class="asset-name">{{ material.filename }}</p>
            <p class="asset-meta">{{ materialKinds[material.kind] }} · {{ ipName(material.ip_id) }} · {{ material.references }} 个脚本引用</p>
            <ul v-if="material.tags.length" class="asset-tags" aria-label="素材标签">
              <li v-for="tag in material.tags" :key="tag">{{ tag }}</li>
            </ul>
            <p v-else class="asset-meta">未设置标签</p>
          </div>
          <button v-if="mayUpload && editing !== material.id" type="button" class="button secondary asset-edit"
                  :disabled="busy" @click="startTags(material)">编辑标签</button>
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
