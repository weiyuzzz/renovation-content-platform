<script setup lang="ts">
import { ref } from 'vue'
import { request, errorMessage, ApiError } from '../api/workspace'

const props = defineProps<{ scriptId:string }>()
const emit = defineEmits<{ sessionExpired:[] }>()
type Deal = { version_no:number; title:string; video_id:string; plan:string|null; day:string; signed_on:string; lead_id?:string }
const data = ref<{items:Deal[]; more:boolean}>()
const model = ref('first')
const page = ref(1)
const error = ref('')
const busy = ref(false)
async function load(number:number) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  data.value = undefined
  try {
    data.value = await request('/growth/scripts/' + props.scriptId + '/deals?model=' + model.value + '&page=' + number)
    page.value = number
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { busy.value = false }
}
function toggle(event:Event) {
  if ((event.target as HTMLDetailsElement).open) void load(1)
}
</script>

<template>
  <details class="directory-surface dashboard-panel script-deals" @toggle="toggle">
    <summary>查看脚本关联成交</summary>
    <label>全部签约 · 归因方式
      <select v-model="model" :disabled="busy" @change="load(1)">
        <option value="first">首触</option><option value="last">末触</option>
      </select>
    </label>
    <p v-if="busy" role="status">正在核对签约来源…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="data">
      <p v-if="!data.items.length">暂无归因到此脚本的签约。</p>
      <p v-for="(row,i) in data.items" :key="i">
        {{ row.title }} V{{ row.version_no }} · 成片 {{ row.video_id.slice(0,8) }} · {{ row.plan ?? '未绑定计划' }}
        · {{ row.day }} 接触 → {{ row.signed_on }} 签约
        <span v-if="row.lead_id"> · 客资编号 {{ row.lead_id }}</span>
      </p>
      <button class="button secondary" :disabled="page===1" @click="load(page-1)">上一页</button>
      第 {{ page }} 页
      <button class="button secondary" :disabled="!data.more" @click="load(page+1)">下一页</button>
    </template>
  </details>
</template>

<style scoped>
.script-deals { overflow-wrap:anywhere; margin-bottom:16px }
summary { cursor:pointer; padding:12px 0 }
select { min-height:44px }
</style>
