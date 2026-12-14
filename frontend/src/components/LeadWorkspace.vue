<script setup lang="ts">
import { ref, watch } from 'vue'
import { ApiError, errorMessage, request, write, type Session } from '../api/workspace'

type Touch = { day:string; source:string; video_id:string; campaign_id:string|null }
type Lead = { id:string; name:string; phone:string; estate:string; craft:string; revision:number; touches:Touch[];
  stage:string; valid:boolean; signed_on:string|null; amount:string|null; designer:string|null; staff:string|null; next_at:string|null }
type Metrics = { count:number; valid:number; deals:number; cost:string; lead_cost:string|null; acquisition_cost?:string|null }
const props = defineProps<{ session:Session; generation:number; period:string; videos:Map<string,string>; plans:{name:string; id:string}[] }>()
const emit = defineEmits<{ sessionExpired:[] }>()
const roles = props.session.user.roles
const csrf = props.session.csrf_token
const edit = !!(roles.operator || roles.lead_staff)
const analyse = !!(roles.owner || roles.operator)
const stages = ['待联系','已联系','量房','报价','签约','流失']
const model = ref('first')
const stage = ref('')
const page = ref(1)
const leads = ref<{items:Lead[]; more:boolean}>()
const summary = ref<{items:(Metrics & {video_id:string})[]; total:Metrics}>()
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const blank = () => ({ name:'', phone:'', estate:'', craft:'', source:'视频', ref:'', day:today })
const contact = ref(blank())
const notice = ref('')
const error = ref('')
const busy = ref(false)
const revealed = ref<{id:string;phone:string}>()
async function showPhone(row:Lead) {
  const result = await request<{phone:string}>('/growth/leads/' + row.id + '/phone', write('POST', undefined, csrf))
  revealed.value = {id:row.id,phone:result.phone}
  setTimeout(() => { if (revealed.value?.id === row.id) revealed.value = undefined }, 15000)
}
const editor = ref<Lead>()
const time = ref('')
const money = (n?:string|null) => n == null ? '—' : '¥' + n
function open(row:Lead) {
  editor.value = {...row}
  time.value = row.next_at ? new Date(Date.parse(row.next_at) + 28800000).toISOString().slice(0,16) : ''
}
async function load() {
  if (analyse) summary.value = await request('/growth/attribution' + props.period + '&model=' + model.value)
  if (edit) leads.value = await request('/growth/leads?page=' + page.value + (stage.value ? '&stage=' + encodeURIComponent(stage.value) : ''))
}
let queued = false
async function run(action?:()=>Promise<void>) {
  if (busy.value) { queued = true; return }
  busy.value = true
  revealed.value = undefined
  notice.value = error.value = ''
  try {
    if (action) await action()
    await load()
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally {
    busy.value = false
    if (queued) { queued = false; void run() }
  }
}
async function capture() {
  const {ref:link, ...body} = contact.value
  const key = link.startsWith('p:') ? 'campaign_id' : 'video_id'
  const result = await request<{merged:boolean}>('/growth/leads', write('POST', {...body, [key]:link.slice(2)}, csrf))
  notice.value = result.merged ? '相同手机号已合并，保留原资料和新来源。' : '已登记客资。'
  contact.value = blank()
  stage.value = ''
  page.value = 1
  editor.value = undefined
}
async function save() {
  const l = editor.value!
  const deal = l.stage === '签约' ? {amount:l.amount, designer:l.designer, signed_on:l.signed_on} : {}
  await request('/growth/leads/' + l.id, write('PUT', {
    stage:l.stage, revision:l.revision, staff:l.staff, valid:l.stage === '签约' || (l.stage !== '待联系' && l.valid),
    next_at:time.value ? time.value + ':00+08:00' : null, ...deal,
  }, csrf))
  notice.value = '已保存跟进记录。'
  editor.value = undefined
}
watch(() => props.generation, () => run(), {immediate:true})
</script>

<template>
  <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
  <p v-if="notice" class="inline-message success" role="status">{{ notice }}</p>
  <section v-if="analyse" class="directory-surface dashboard-panel">
    <h2>成片归因</h2>
    <label>归因方式
      <select v-model="model" @change="run()" :disabled="busy">
        <option value="first">首触</option><option value="last">末触</option>
      </select>
    </label>
    <p class="page-description">按统计截止日已登记的来源归因，线索按接触日、签约按成交日统计。有效线索须已接通且有意向。</p>
    <template v-if="summary">
      <dl class="dashboard-totals">
        <div><dt>有效 / 去重线索</dt><dd>{{ summary.total.valid }} / {{ summary.total.count }}</dd></div>
        <div><dt>有效线索成本</dt><dd>{{ money(summary.total.lead_cost) }}</dd></div>
        <div><dt>签约单数</dt><dd>{{ summary.total.deals }}</dd></div>
        <div v-if="roles.owner"><dt>真实获客成本</dt><dd>{{ money(summary.total.acquisition_cost) }}</dd></div>
      </dl>
      <article v-for="r in summary.items" :key="r.video_id">
        <strong>{{ videos.get(r.video_id) }}</strong>
        <p>消耗 {{ money(r.cost) }}　有效 {{ r.valid }} / {{ r.count }}　有效线索成本 {{ money(r.lead_cost) }}　签约 {{ r.deals }}</p>
      </article>
    </template>
  </section>
  <section v-if="edit" class="directory-surface dashboard-panel">
    <h2>登记客资</h2>
    <p class="page-description">仅填写模拟资料。相同手机号会追加来源，保留原跟进信息。</p>
    <form class="growth-form" @submit.prevent="run(capture)">
      <label>客户姓名<input v-model.trim="contact.name" required maxlength="60"></label>
      <label>模拟手机号<input type="tel" required pattern="1[3-9][0-9]{9}" maxlength="11" v-model="contact.phone"></label>
      <label>意向楼盘<input v-model="contact.estate" maxlength="120"></label>
      <label>意向工艺<input v-model="contact.craft" maxlength="120"></label>
      <label>来源类型<select v-model="contact.source"><option v-for="s in ['视频','私信','表单','直播']" :key="s">{{ s }}</option></select></label>
      <label>来源关联<select v-model="contact.ref" required>
        <option value="">请选择成片或计划</option>
        <optgroup label="投放计划"><option v-for="p in plans" :key="p.id" :value="'p:'+p.id">{{ p.name }}</option></optgroup>
        <optgroup label="成片"><option v-for="[id,label] in videos" :key="id" :value="'v:'+id">{{ label }}</option></optgroup>
      </select></label>
      <label>接触日期<input v-model="contact.day" type="date" required></label>
      <button class="button primary" :disabled="busy">登记客资</button>
    </form>
    <h2>跟进台账</h2>
    <label>阶段筛选 <select v-model="stage" :disabled="busy" @change="page=1;run()"><option value="">全部阶段</option>
      <option v-for="s in stages" :key="s">{{ s }}</option></select></label>
    <p v-if="!leads?.items.length">当前阶段没有记录。</p>
    <article v-for="l in leads?.items" :key="l.id">
      <strong>{{ l.name }} · {{ revealed?.id === l.id ? revealed.phone : l.phone }} · {{ l.stage }}</strong>
      <button v-if="revealed?.id !== l.id" class="button subtle" :disabled="busy" @click="run(() => showPhone(l))">查看号码（留痕）</button>
      <button v-else class="button subtle" @click="revealed=undefined">隐藏</button>
      <p>{{ l.estate }}　{{ l.craft }}　跟进人 {{ l.staff || '待分配' }}　下次跟进 {{ l.next_at ? new Date(l.next_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}) : '待定' }}</p>
      <details><summary>{{ l.touches.length }} 次接触</summary>
        <p v-for="(t,i) in l.touches" :key="i">{{ t.day }} · {{ t.source }} · {{ plans.find(p => p.id === t.campaign_id)?.name }} {{ videos.get(t.video_id) }}</p>
      </details>
      <button class="button secondary" @click="open(l)">记录跟进</button>
      <form v-if="editor && editor.id === l.id" class="growth-form" @submit.prevent="run(save)">
        <label>跟进人<input v-model="editor.staff" required maxlength="60"></label>
        <label>跟进阶段<select v-model="editor.stage"><option v-for="s in stages" :key="s">{{ s }}</option></select></label>
        <label v-if="!['待联系','签约'].includes(editor.stage)"><span><input style="width:auto" type="checkbox" v-model="editor.valid"> 已接通且有意向</span></label>
        <label>下次跟进（北京）<input type="datetime-local" v-model="time"></label>
        <template v-if="editor.stage === '签约'">
          <label>签约日期<input type="date" v-model="editor.signed_on" required></label>
          <label>成交金额（元）<input type="number" min="0.01" step="0.01" v-model="editor.amount" required></label>
          <label>设计师<input v-model="editor.designer" required maxlength="60"></label>
        </template>
        <button class="button primary" :disabled="busy">保存跟进</button>
        <button class="button secondary" type="button" @click="editor=undefined">取消</button>
      </form>
    </article>
    <button class="button secondary" :disabled="busy || page===1" @click="page--;run()">上一页</button>
    第 {{ page }} 页
    <button class="button secondary" :disabled="busy || !leads?.more" @click="page++;run()">下一页</button>
  </section>
</template>
