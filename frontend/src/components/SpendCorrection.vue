<script setup lang="ts">
import { ref } from 'vue'
import { ApiError, errorMessage, request, write } from '../api/workspace'
type Values = { cost:string; impressions:number; clicks:number; forms:number }
type Change = Values & { revision:number; reason:string; created_at:string }
const props = defineProps<{ row:Values & {id:string; revision:number}; csrf:string; operator:boolean }>()
const emit = defineEmits<{ corrected:[]; sessionExpired:[] }>()
const path = '/growth/spend/' + props.row.id + '/corrections'
const history = ref<{original:Values; items:Change[]}>()
const edit = ref<Values>()
const reason = ref('')
const check = ref(false)
const busy = ref(false)
const error = ref('')
function describe(v:Values) {
  return '消耗 ¥' + v.cost + ' · 曝光 ' + v.impressions + ' · 点击 ' + v.clicks + ' · 表单 ' + v.forms
}
function begin() {
  const {cost,impressions,clicks,forms} = props.row
  edit.value = {cost,impressions,clicks,forms}
  check.value = false
  reason.value = error.value = ''
}
async function run(save:boolean) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (save && check.value && edit.value) {
      await request(path, write('POST', {...edit.value, reason:reason.value, confirmed:true,
        expected_revision:props.row.revision}, props.csrf))
      edit.value = undefined
      emit('corrected')
    } else if (!save) {
      history.value = history.value ? undefined : await request(path)
    }
  } catch (e) {
    check.value = false
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { busy.value = false }
}
</script>

<template>
  <button v-if="row.revision" class="button subtle" :disabled="busy" @click="run(false)">{{ history ? '收起更正' : '更正记录' }} · {{ row.revision }}</button>
  <button v-if="operator && !edit" class="button secondary" :disabled="busy" @click="begin">更正本行</button>
  <div v-if="history">
    <p>原始行 · {{ describe(history.original) }}</p>
    <p v-for="item in history.items" :key="item.revision">第 {{ item.revision }} 次 · {{ item.reason }} · {{ new Date(item.created_at).toLocaleString('zh-CN',{ timeZone:'Asia/Shanghai' }) }} · {{ describe(item) }}</p>
  </div>
  <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
  <div v-if="edit" class="edit">
    <form v-if="!check" class="growth-form" @submit.prevent="check=true">
      <label>更正消耗（元）<input required type="text" inputmode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" v-model.trim="edit.cost"></label>
      <label>更正曝光<input required type="number" min="0" max="2147483647" v-model="edit.impressions"></label>
      <label>更正点击<input required type="number" min="0" :max="edit.impressions" v-model="edit.clicks"></label>
      <label>更正表单数<input required type="number" min="0" max="2147483647" v-model="edit.forms"></label>
      <label>更正原因<select v-model="reason" required><option value="">请选择</option>
        <option>报表修订</option><option>录入错误</option><option>重复计费冲正</option>
      </select></label>
      <button class="button secondary">核对更正</button>
    </form>
    <div v-else>
      <p>原值 · {{ describe(row) }}</p>
      <p>新值 · {{ describe(edit) }}</p>
      <p>{{ reason }} · 保留原始行并重算消耗、预算和归因。仅用于演练，不发起真实扣费或退款。</p>
      <button class="button primary" :disabled="busy" @click="run(true)">确认更正</button>
      <button class="button secondary" :disabled="busy" @click="check=false">返回修改</button>
    </div>
    <button class="button subtle" :disabled="busy" @click="edit=undefined">取消更正</button>
  </div>
</template>

<style scoped>
.edit {padding:12px 16px;background:#eff4f8;margin-top:10px}
</style>
