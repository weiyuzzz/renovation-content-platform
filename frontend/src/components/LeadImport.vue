<script setup lang="ts">
import { ref } from 'vue'
import { ApiError, errorMessage, request } from '../api/workspace'

type Counts = { created:number; merged:number; skipped:number }
type Preview = Counts & { preview_hash:string; errors:{ row:number; message:string }[] }
const props = defineProps<{ csrf:string }>()
const emit = defineEmits<{ imported:[]; sessionExpired:[] }>()
const file = ref<HTMLInputElement>()
const preview = ref<Preview>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const counts = (r:Counts) => '新增 ' + r.created + ' 人，追加 ' + r.merged + ' 次接触，跳过 ' + r.skipped + ' 条重复记录'
function reset() {
  preview.value = undefined
  notice.value = error.value = ''
}
async function submit(confirm:boolean) {
  const body = file.value?.files?.[0]
  if (!body || busy.value) return
  const hash = preview.value?.preview_hash
  reset()
  busy.value = true
  try {
    const options = {method:'POST', headers:{'X-CSRF-Token':props.csrf}, body, signal:AbortSignal.timeout(60000)}
    if (confirm && hash) {
      const result = await request<Counts>('/growth/leads/import', {
        ...options, headers:{...options.headers, 'X-Preview-Hash':hash},
      })
      notice.value = '已处理客资，' + counts(result)
      file.value!.value = ''
      emit('imported')
    } else {
      preview.value = await request<Preview>('/growth/leads/import/preflight', options)
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { busy.value = false }
}
</script>

<template>
  <details>
    <summary>批量导入客资</summary>
    <a href="/api/v1/workspace/growth/leads/template">下载客资模板</a>
    <p class="page-description">每行关联一个计划。为每次接触填写全库唯一的来源记录号，重导时保留原号。相同手机号保留原档案。只用模拟数据，单页最多 500 行、1 MB。</p>
    <form class="growth-form" @submit.prevent="submit(false)">
      <label>客资工作簿<input type="file" ref="file" accept=".xlsx" :disabled="busy" @change="reset" required></label>
      <button class="button secondary" :disabled="busy">预检客资</button>
    </form>
    <p v-if="busy" role="status">正在核对客资…</p>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="notice" class="inline-message success" role="status">{{ notice }}</p>
    <template v-if="preview">
      <p role="status">预计{{ counts(preview) }}</p>
      <div v-if="preview.errors.length" class="inline-message error" role="alert">
        请修改后重新预检，整批尚未写入。
        <p v-for="item in preview.errors" :key="item.row">第 {{ item.row }} 行 · {{ item.message }}</p>
      </div>
      <button v-else-if="preview.created + preview.merged" class="button primary" :disabled="busy" @click="submit(true)">确认导入客资</button>
    </template>
  </details>
</template>
