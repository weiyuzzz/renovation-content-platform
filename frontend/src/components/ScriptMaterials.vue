<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { listMaterials, materialKinds, type Material, type MaterialReference } from '../api/materials'
import { ApiError, errorMessage } from '../api/workspace'

const props = defineProps<{ ipId: string; editable: boolean; frozen: boolean }>()
const chosen = defineModel<MaterialReference[]>({ required: true })
const emit = defineEmits<{ sessionExpired: [] }>()
const picker = ref(false)
const q = ref('')
const searchField = ref<HTMLInputElement>()
const items = ref<Material[]>([])
const loading = ref(false)
const error = ref('')
const page = ref(1)
const total = ref(0)
const currentPageCount = computed(() => Math.ceil(total.value / 12))
let sequence = 0

watch(() => props.ipId, () => {
  sequence++
  picker.value = false
  q.value = ''
  items.value = []
})

async function load(target = 1) {
  const ticket = ++sequence
  if (!props.ipId) return
  error.value = ''
  loading.value = true
  try {
    const data = await listMaterials({ ip: props.ipId, q: q.value.trim(), ready: true, page: target })
    if (ticket !== sequence) return
    items.value = data.items
    total.value = data.total
    page.value = target
  } catch (failure) {
    if (ticket !== sequence) return
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else error.value = errorMessage(failure)
  } finally {
    if (ticket === sequence) loading.value = false
  }
}
async function toggle() {
  picker.value = !picker.value
  if (picker.value) {
    await nextTick()
    searchField.value?.focus()
    await load()
  }
}
const has = (id: string) => chosen.value.some(item => item.material_id === id)
function add(item: Material) {
  if (!props.editable || has(item.id) || chosen.value.length >= 50 || item.ip_id !== props.ipId) return
  chosen.value = [...chosen.value, { ...item, material_id: item.id, usage_position: null }]
}
function remove(id: string) {
  chosen.value = chosen.value.filter(item => item.material_id !== id)
}
</script>

<template>
  <section class="directory-surface script-section script-assets" aria-labelledby="script-assets-title">
    <div class="asset-section-heading">
      <h2 id="script-assets-title">{{ frozen ? '版本素材' : '素材引用' }}</h2>
      <button v-if="editable" type="button" class="button secondary" :disabled="!ipId" :aria-expanded="picker"
              @click="toggle">{{ picker ? '关闭选择' : '选择素材' }}</button>
    </div>
    <p v-if="!chosen.length" class="page-description">{{ frozen ? '该版本没有素材引用。' : '尚未引用素材。' }}</p>
    <ul v-else class="script-asset-list">
      <li v-for="item in chosen" :key="item.material_id">
        <div class="script-asset-entry">
          <img v-if="item.thumbnail_url" :src="item.thumbnail_url" alt="" loading="lazy">
          <div>
            <a v-if="item.file_url" :href="item.file_url" target="_blank" rel="noopener">{{ item.filename }}</a>
            <span v-else>{{ item.filename }}</span>
            <p class="asset-meta">{{ materialKinds[item.kind] }}<template v-if="!item.file_url"> · 文件不可用</template></p>
          </div>
          <button v-if="editable" type="button" class="button secondary" :aria-label="'移除 ' + item.filename"
                  @click="remove(item.material_id)">移除</button>
        </div>
        <label v-if="editable">用途位置<input v-model="item.usage_position" maxlength="120" placeholder="如开头、封面"></label>
        <p v-else-if="item.usage_position" class="asset-meta">用途 · {{ item.usage_position }}</p>
      </li>
    </ul>
    <div v-if="picker && editable" class="script-asset-picker">
      <form class="script-asset-search" @submit.prevent="load()">
        <label>素材关键字<input ref="searchField" v-model="q" type="search" maxlength="120" placeholder="文件名或标签"></label>
        <button type="submit" class="button secondary" :disabled="loading">搜索</button>
      </form>
      <p v-if="loading" role="status" class="page-description">正在读取当前 IP 的素材…</p>
      <p v-else-if="error" role="alert" class="inline-message error">{{ error }}</p>
      <p v-else-if="!items.length" class="page-description">当前 IP 下没有符合条件的可用素材。</p>
      <ul v-else class="script-asset-list">
        <li v-for="item in items" :key="item.id" class="script-asset-entry">
          <img v-if="item.thumbnail_url" :src="item.thumbnail_url" alt="" loading="lazy">
          <div><span>{{ item.filename }}</span><p class="asset-meta">{{ materialKinds[item.kind] }}</p></div>
          <button type="button" class="button secondary" :disabled="has(item.id) || chosen.length >= 50"
                  :aria-label="(has(item.id) ? '已引用 ' : '引用 ') + item.filename"
                  @click="add(item)">{{ has(item.id) ? '已引用' : '引用' }}</button>
        </li>
      </ul>
      <nav v-if="!loading && currentPageCount > 1" class="asset-actions" aria-label="可引用素材分页">
        <button type="button" class="button secondary" :disabled="page === 1" @click="load(page - 1)">上一页</button>
        <span>{{ page }} / {{ currentPageCount }}</span>
        <button type="button" class="button secondary" :disabled="page === currentPageCount" @click="load(page + 1)">下一页</button>
      </nav>
    </div>
  </section>
</template>
