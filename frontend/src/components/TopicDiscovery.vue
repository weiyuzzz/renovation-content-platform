<script setup lang="ts">
import { ref } from 'vue'
import { ApiError, errorMessage, request, write } from '../api/workspace'
import type { IpOption } from '../api/operations'

interface Idea {
  analysis_id: string; key: string; title: string; reason: string; description: string; video_id: string
}
interface Video {
  plan_id: string; title: string; baseline_samples: number; baseline_median: string | null
  views: string | null; is_breakout: boolean | null; gaps: string[]; pattern: string | null
}
interface Discovery {
  ideas: Idea[]; has_sources: boolean
  report: { start: string; end: string; minimum: number; multiplier: number
    hits: number; videos: Video[]; patterns: [string, number][] }
}

const props = defineProps<{ ips: IpOption[]; csrf: string; initialIp: string }>()
const emit = defineEmits<{ sessionExpired: []; adopted: [id: string] }>()
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const end = ref(today)
const ip = ref(props.ips.find(i => i.id === props.initialIp)?.id || props.ips[0].id)
const busy = ref(false)
const error = ref('')
const result = ref<Discovery>()

function clear() {
  result.value = undefined
  error.value = ''
}
async function run(idea?: Idea) {
  if (busy.value) return
  const name = props.ips.find(i => i.id === ip.value)?.canonical_name
  if (idea && !window.confirm(`已核对来源及适用性，将「${idea.title}」加入「${name}」的待写选题？`)) return
  busy.value = true
  clear()
  const url = '/topics/discovery/' + ip.value
  try {
    if (idea) {
      const saved = await request<{ id: string }>(url + '/accept?end=' + end.value,
        write('POST', { key: idea.key, confirmed: true }, props.csrf))
      emit('adopted', saved.id)
    } else {
      result.value = await request<Discovery>(url + '?end=' + end.value, write('POST', undefined, props.csrf))
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) emit('sessionExpired')
    else error.value = errorMessage(e)
  } finally { busy.value = false }
}
</script>

<template>
  <details class="discovery">
    <summary>爆款结构与选题推荐 · 离线规则</summary>
    <form class="operations-filters" @submit.prevent="run()">
      <label>推荐 IP<select v-model="ip" :disabled="busy" @change="clear">
        <option v-for="item in ips" :key="item.id" :value="item.id">{{ item.canonical_name }}</option>
      </select></label>
      <label>发布截止日（北京）<input v-model="end" required type="date" min="2000-01-01" :max="today" :disabled="busy" @input="clear"></label>
      <button class="button primary" :disabled="busy">{{ busy ? '处理中…' : '查看结构与建议' }}</button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="result">
      <h3>播放观测 · {{ result.report.start }} 至 {{ result.report.end }}</h3>
      <p>同一抖音账号前 30 日，发布时已有至少 {{ result.report.minimum }} 条有效七日快照。七日播放达到正中位数的 {{ result.report.multiplier }} 倍计为命中。</p>
      <p role="status">共 {{ result.report.videos.length }} 条成片，命中 {{ result.report.hits }} 条。{{ !result.report.videos.length ? '该时段无已发布抖音成片，可调整截止日。' : '' }}</p>
      <p v-for="[pattern, count] in result.report.patterns" :key="pattern">{{ pattern }} · {{ count }} 条</p>
      <details v-if="result.report.videos.length">
        <summary>逐条核对播放和样本缺口</summary>
        <section v-for="video in result.report.videos" :key="video.plan_id">
          <strong><a :href="'/schedule/' + video.plan_id">{{ video.title }}</a> · {{ video.is_breakout === null ? '未判定' : video.is_breakout ? '命中' : '未命中' }}</strong>
          <p>七日播放 {{ video.views ?? '—' }} · 基线 {{ video.baseline_samples }} 条 · 中位数 {{ video.baseline_median ?? '—' }}</p>
          <p v-if="video.gaps.length">{{ video.gaps.join('，') }}</p>
          <p v-if="video.pattern">{{ video.pattern }}</p>
        </section>
      </details>
      <h3>选题建议 · 待人工核对</h3>
      <p>结构标签来自命中脚本的关键词，不能说明播放原因。建议按人设和最近 50 份拆解匹配，已排除同 IP 重复标题。</p>
      <p v-if="!result.has_sources">请先在<a href="/benchmark">对标库</a>为这个 IP 保存一份拆解。</p>
      <p v-else-if="!result.ideas.length">去重并过滤禁谈词后暂无新建议，可补充其他场景的拆解。</p>
      <section v-for="idea in result.ideas" :key="idea.key" class="idea">
        <strong>{{ idea.title }}</strong>
        <p>{{ idea.reason }} · <a :href="'/benchmark?analysis=' + idea.analysis_id + '#video-' + idea.video_id">查看拆解来源</a></p>
        <p>{{ idea.description }}</p>
        <button type="button" class="button secondary" :disabled="busy" @click="run(idea)">核对并加入选题池</button>
      </section>
    </template>
  </details>
</template>

<style scoped>
.discovery { padding: 12px 16px; background: var(--paper); border: 1px solid var(--line); overflow-wrap: anywhere; }
summary { cursor: pointer; color: var(--accent-hover); font-weight: 600; padding: 8px 0; }
form { margin: 10px 0; }
section { border-top: 1px solid var(--line); padding: 14px 0; }
h3 { font-size: 16px; margin: 18px 0 6px; }
p { color: var(--muted); margin: 6px 0; font-size: 14px; }
a { color: var(--accent-hover); }
[role=alert] { color: var(--danger); }
</style>
