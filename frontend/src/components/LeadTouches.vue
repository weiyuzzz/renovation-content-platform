<script setup lang="ts">
import { ref } from 'vue'
import { request, ApiError, errorMessage } from '../api/workspace'

type Touch = { day:string; source:string; label:string; campaign:string|null; script_id?:string }
const props = defineProps<{ id:string; count:number }>()
const emit = defineEmits<{ sessionExpired:[] }>()
const page = ref(1)
const busy = ref(false)
const error = ref('')
const data = ref<{ items:Touch[]; more:boolean }>()
async function load(number:number) {
  if (busy.value) return
  busy.value = true
  data.value = undefined
  error.value = ''
  try {
    data.value = await request('/growth/leads/' + props.id + '/touches?page=' + number)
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
  <details @toggle="toggle">
    <summary>{{ count }} 次接触</summary>
    <p v-if="busy" role="status">正在读取接触记录…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="data">
      <p v-for="(t,i) in data.items" :key="i">
        {{ t.day }} · {{ t.source }} · {{ t.campaign ?? '未绑定计划' }} · {{ t.label }}
        <a v-if="t.script_id" :href="'/scripts/' + t.script_id">查看关联脚本</a>
      </p>
      <nav v-if="data.more || page>1" aria-label="接触记录翻页">
        <button class="button secondary" :disabled="page===1" @click="load(page-1)">上一页</button>
        第 {{ page }} 页
        <button class="button secondary" :disabled="!data.more" @click="load(page+1)">下一页</button>
      </nav>
    </template>
  </details>
</template>
