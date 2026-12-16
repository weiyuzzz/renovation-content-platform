<script setup lang="ts">
import { ref } from 'vue'
import { ApiError, errorMessage, request, write, type Session } from '../api/workspace'
import type { IpOption } from '../api/operations'
import QualityReview from './QualityReview.vue'

type Template = { model: string; timeout: number; opening: string; focus: string; ending: string }
type Revision = { revision: number; settings: Template }
type Studio = { active: Revision; history: Revision[]; prompt: string }
type Evaluation = { prompt: string; results: { scene: string; sample: string
  quality: { passed: number; items: { label: string; detail: string; passed: boolean }[] } }[] }
const props = defineProps<{ ips: IpOption[]; session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const ip = ref(props.ips[0].id)
const studio = ref<Studio>()
const draft = ref<Template>()
const evaluation = ref<Evaluation>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const models: Record<string,string> = { local:'本机模拟', 'gpt-4.1-mini':'GPT-4.1 mini · 接口模拟', 'gpt-4.1':'GPT-4.1 · 接口模拟' }
const defaults: Template = { model: 'local', timeout: 3, opening: '跟随人设', focus: '跟随人设', ending: '现场核对' }
function use(template: Template) {
  draft.value = { ...template }
  evaluation.value = undefined
  notice.value = ''
}
async function run(action: 'load' | 'evaluate' | 'publish') {
  if (busy.value) return
  if (action === 'publish' && !window.confirm('应用到此 IP 的全部编导？旧预览将失效，已有脚本不变。')) return
  busy.value = true
  notice.value = error.value = ''
  evaluation.value = undefined
  const url = '/topics/model/' + ip.value + '/studio'
  try {
    if (action === 'evaluate' && draft.value) {
      evaluation.value = await request<Evaluation>(url + '/evaluate', write('POST', draft.value, props.session.csrf_token))
      return
    }
    if (action === 'publish' && draft.value && studio.value) {
      await request(url + '/publish', write('PUT', { ...draft.value, revision: studio.value.active.revision }, props.session.csrf_token))
    }
    studio.value = undefined
    draft.value = undefined
    studio.value = await request<Studio>(url)
    use(studio.value.active.settings)
    if (action === 'publish') notice.value = '模板已应用，请重新生成建议。'
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    error.value = errorMessage(e)
  } finally { busy.value = false }
}
</script>
<template>
  <details class="studio" @toggle="!studio && ($event.target as HTMLDetailsElement).open && run('load')">
    <summary>模型配置与提示词模板</summary>
    <div class="operations-filters">
      <label>模板所属 IP<select v-model="ip" :disabled="busy" @change="run('load')">
        <option v-for="item in ips" :key="item.id" :value="item.id">{{ item.canonical_name }}</option>
      </select></label>
      <button class="button secondary" :disabled="busy" @click="run('load')">刷新模板</button>
    </div>
    <p v-if="busy" role="status">正在处理…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="studio && draft">
      <div class="active"><strong>当前第 {{ studio.active.revision }} 版 · {{ models[studio.active.settings.model] }}</strong>
        <p>{{ studio.prompt }}</p></div>
      <p>接口模拟使用本机响应，不会发送内容或扣费。模型与超时用于模拟建议，提示词设置同时影响离线脚本。</p>
      <form @submit.prevent="run('evaluate')" @input="evaluation = undefined; notice = ''">
        <fieldset :disabled="busy" class="operations-filters">
          <label>模型方案<select v-model="draft.model">
            <option v-for="(label, key) in models" :key="key" :value="key">{{ label }}</option>
          </select></label>
          <label>超时（秒）<input v-model.number="draft.timeout" type="number" min="1" max="8" required></label>
          <label>开场方式<select v-model="draft.opening"><option>跟随人设</option><option>问题切入</option><option>先看结果</option></select></label>
          <label>讲解重点<select v-model="draft.focus"><option>跟随人设</option><option>验收细节</option><option>空间动线</option><option>预算核对</option></select></label>
          <label>结尾引导<select v-model="draft.ending"><option>现场核对</option><option>收藏清单</option><option>留言互动</option></select></label>
        </fieldset>
        <div class="operations-actions">
          <button class="button primary" :disabled="busy">评估四个合成样例</button>
          <button v-if="session.user.roles.operator" type="button" class="button secondary" :disabled="busy" @click="run('publish')">保存为新版本</button>
          <button type="button" class="button subtle" :disabled="busy" @click="use(defaults)">载入默认值</button>
        </div>
      </form>
      <p role="status" v-if="notice">{{ notice }}</p>
      <section v-if="evaluation" aria-label="合成样例评估">
        <p>{{ evaluation.prompt }} 仅检查文本规则，事实和拍摄授权需人工核对。</p>
        <div class="samples">
          <details v-for="row in evaluation.results" :key="row.scene">
            <summary>{{ row.scene }} · 通过 {{ row.quality.passed }}/{{ row.quality.items.length }}</summary>
            <p class="copy">{{ row.sample }}</p><QualityReview :report="row.quality" />
          </details>
        </div>
      </section>
      <details v-if="studio.history.length">
        <summary>最近 10 个版本</summary>
        <div v-for="item in studio.history" :key="item.revision" class="revision">
          <span>第 {{ item.revision }} 版 · {{ models[item.settings.model] }} · {{ item.settings.timeout }} 秒 · {{ item.settings.opening }} / {{ item.settings.focus }} / {{ item.settings.ending }}</span>
          <button class="button secondary" :disabled="busy" @click="use(item.settings)">载入第 {{ item.revision }} 版</button>
        </div>
      </details>
    </template>
  </details>
</template>
<style scoped>
.studio { padding: 12px 16px; background: var(--paper); border: 1px solid var(--line); overflow-wrap: anywhere; }
summary { cursor: pointer; color: var(--accent-hover); padding: 10px 0; font-weight: 600; }
fieldset { min-width: 0; padding: 8px 0 16px; border: 0; margin: 0; }
p { font-size: 14px; color: var(--muted); margin: 8px 0; }
.active { padding: 12px; margin-top: 12px; border-left: 3px solid var(--accent); background: var(--tint); }
.active p { margin-bottom: 0; }
.samples { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,230px),1fr)); gap: 10px; align-items: start; }
.samples details { padding: 0 12px; border: 1px solid var(--line); }
.copy { white-space: pre-line; }
.revision { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; padding: 10px 0; border-top: 1px solid var(--line); }
[role=alert] { color: var(--danger); }
</style>
