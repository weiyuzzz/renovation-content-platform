<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { contentApi, states, type Milestone, type Publication } from '../api/content'
import { ApiError, errorMessage, type Session } from '../api/workspace'

const props = defineProps<{ planId: string; session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const canWrite = computed(() => Boolean(props.session.user.roles.operator))
const data = ref<Publication>()
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const dayNames = { 1: '首日', 3: '三日', 7: '七日' } as const
const numberFields = { views: '播放量', likes: '点赞数', comments: '评论数' } as const
const sourceNames: Record<string, string> = { trial_file: '演练文件', trial_online: '演练只读采样', manual: '人工录入', mock: 'Mock 数据', seed: '种子数据', import: '历史导入' }
const registration = ref({ advertise: false, platform_account_id: '', external_video_id: '', url: '', published_at: '' })
const editing = ref<Milestone | null>(null)
const observationDate = ref('')
const playback = ref({ observed_at: '', views: '', likes: '', comments: '', completion_rate: '' })
const playbackTitle = ref<HTMLHeadingElement>()
const formatter = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
function localValue(value: string) {
  const parts = new Map(formatter.formatToParts(new Date(value)).map(part => [part.type, part.value]))
  return parts.get('year') + '-' + parts.get('month') + '-' + parts.get('day') +
    'T' + parts.get('hour') + ':' + parts.get('minute') + ':' + parts.get('second')
}
const displayTime = (value: string) => localValue(value).replace(/:00$/, '').replace('T', ' ')
const isoTime = (value: string) => value + (value.length === 16 ? ':00' : '') + '+08:00'
const showCount = (value: string | null) => value === null ? '未提供' : BigInt(value).toLocaleString('zh-CN')
const showRate = (value: string) => String(Number((Number(value) * 100).toFixed(3)))
const back = computed(() => data.value ? '/schedule?date=' + localValue(data.value.plan.scheduled_at).slice(0, 10) : '/schedule')

function problem(failure: unknown) {
  if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
  else error.value = errorMessage(failure)
}
async function load() {
  try {
    data.value = await contentApi.publication(props.planId)
    if (data.value.accounts.length === 1) registration.value.platform_account_id = data.value.accounts[0]!.id
  } catch (failure) { problem(failure) }
  finally { loading.value = false }
}
async function register() {
  if (busy.value) return
  const externalId = registration.value.external_video_id.trim()
  if (!externalId) {
    error.value = '请输入抖音视频 ID。'
    return
  }
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await contentApi.registerPublication(props.planId, {
      ...registration.value, external_video_id: externalId, url: registration.value.url.trim(),
      published_at: isoTime(registration.value.published_at),
    }, props.session.csrf_token)
    data.value = await contentApi.publication(props.planId)
    notice.value = '已登记发布，可以回填播放数据。'
    await nextTick()
    playbackTitle.value?.focus()
  } catch (failure) { problem(failure) }
  finally { busy.value = false }
}
async function openEditor(day: Milestone) {
  const issued = data.value?.video?.published_at
  const target = issued ? localValue(new Date(Date.parse(issued) + day * 86400000).toISOString()).slice(0, 10) : ''
  const current = localValue(new Date().toISOString())
  const snapshot = data.value?.metrics.find(slot => slot.milestone === day)?.snapshot
  error.value = ''
  notice.value = ''
  observationDate.value = target
  editing.value = day
  playback.value = {
    observed_at: snapshot ? localValue(snapshot.observed_at) : current.startsWith(target) ? current : '',
    views: snapshot?.views ?? '', likes: snapshot?.likes ?? '', comments: snapshot?.comments ?? '',
    completion_rate: snapshot?.completion_rate == null ? '' : showRate(snapshot.completion_rate),
  }
  await nextTick()
  document.getElementById('playback-observed-' + day)?.focus()
}
function closeEditor() {
  const day = editing.value
  editing.value = null
  void nextTick(() => document.getElementById('playback-action-' + day)?.focus())
}
async function savePlayback() {
  const day = editing.value
  const video = data.value?.video
  if (!day || !video || busy.value) return
  error.value = ''
  notice.value = ''
  const { observed_at, views, likes, comments, completion_rate } = playback.value
  if ([views, likes, comments].some(value => value && BigInt(value) > 9223372036854775807n)) {
    error.value = '播放量、点赞数和评论数不能超过 9,223,372,036,854,775,807。'
    return
  }
  busy.value = true
  try {
    await contentApi.savePlayback(video.id, day, {
      observed_at: isoTime(observed_at), views: views || null, likes: likes || null, comments: comments || null,
      completion_rate: completion_rate === '' ? null : (Number(completion_rate) / 100).toFixed(5),
    }, props.session.csrf_token)
    data.value = await contentApi.publication(props.planId)
    notice.value = dayNames[day] + '播放数据已保存。'
    closeEditor()
  } catch (failure) { problem(failure) }
  finally { busy.value = false }
}

onMounted(load)
</script>

<template>
  <section class="content-area" aria-labelledby="publication-title">
    <a class="publication-back" :href="back">返回排期日历</a>
    <header class="directory-heading">
      <div>
        <h1 id="publication-title">发布与播放数据</h1>
        <p class="page-description">按北京时间，发布日为第 0 天。可补录第 1、3、7 天实际观察的数据。</p>
      </div>
    </header>
    <p v-if="loading" role="status" class="table-state">正在读取排期…</p>
    <p v-if="error && !data" class="inline-message error editor-feedback" role="alert">{{ error }}</p>
    <template v-if="data">
      <section class="directory-surface publication-panel" aria-labelledby="publication-script">
        <div class="publication-panel-heading">
          <h2 id="publication-script">{{ data.plan.title }}</h2>
          <span class="publication-state">{{ states[data.plan.status] }}</span>
        </div>
        <dl class="publication-facts">
          <div><dt>发布 IP</dt><dd>{{ data.plan.ip_name }}</dd></div>
          <div><dt>定稿版本</dt><dd><a :href="'/scripts/' + data.plan.script_id">v{{ data.plan.version_no }} · 查看脚本</a></dd></div>
          <div><dt>计划时间（北京）</dt><dd>{{ displayTime(data.plan.scheduled_at) }}</dd></div>
        </dl>
      </section>

      <section class="directory-surface publication-panel" aria-labelledby="registration-title">
        <h2 id="registration-title">{{ data.video ? '发布记录' : '登记发布' }}</h2>
        <dl v-if="data.video" class="publication-facts">
          <div><dt>抖音账号</dt><dd>{{ data.video.handle }}</dd></div>
          <div><dt>投放意向</dt><dd>{{ data.video.ad_request_id ? "已创建投放计划占位" : "未勾选" }}</dd></div>
          <div><dt>抖音视频 ID</dt><dd>{{ data.video.external_video_id ?? '未关联' }}</dd></div>
          <div><dt>实际发布时间（北京）</dt><dd>{{ displayTime(data.video.published_at) }}</dd></div>
          <div><dt>来源</dt><dd>{{ sourceNames[data.video.source] ?? data.video.source }}</dd></div>
          <div class="publication-video-link"><dt>成片链接</dt><dd>
            <a :href="data.video.url" target="_blank" rel="noopener noreferrer">{{ data.video.url }}</a>
          </dd></div>
        </dl>
        <template v-else-if="canWrite && data.plan.status === 'scheduled'">
          <p class="page-description">视频在抖音发布后，填写成片信息。</p>
          <form v-if="data.accounts.length" class="publication-form" @submit.prevent="register">
            <p v-if="error" class="inline-message error publication-wide" role="alert">{{ error }}</p>
            <label>抖音账号<select v-model="registration.platform_account_id" required>
              <option value="">请选择有效账号</option>
              <option v-for="account in data.accounts" :key="account.id" :value="account.id">{{ account.handle }}</option>
            </select></label>
            <label>抖音视频 ID<input v-model="registration.external_video_id" maxlength="191" required></label>
            <label>成片链接<input type="url" v-model="registration.url" maxlength="2048" required></label>
            <label>实际发布时间（北京）<input type="datetime-local" step="1" v-model="registration.published_at" required></label>
            <label class="publication-wide"><span><input type="checkbox" style="width:auto;vertical-align:middle"
              v-model="registration.advertise"> 需要投放（创建待填写计划，不会自动扣费）</span></label>
            <div class="publication-wide editor-actions">
              <button type="submit" class="button primary" :disabled="busy">{{ busy ? '正在保存…' : '确认登记发布' }}</button>
            </div>
          </form>
          <p v-else class="inline-message">该 IP 暂无启用的抖音账号，请先维护账号资料。</p>
        </template>
        <p v-else class="page-description">{{ data.plan.status === 'published' ? '没有可读取的成片记录。' : '等待操盘手登记发布。' }}</p>
      </section>

      <section class="directory-surface publication-panel" aria-labelledby="playback-title">
        <h2 id="playback-title" ref="playbackTitle" tabindex="-1">播放数据</h2>
        <p v-if="!data.video" class="page-description">完成发布登记后可填写观察数据。</p>
        <p v-else class="page-description">每个节点保存一份快照，留空代表该指标未提供。</p>
        <p v-if="notice" class="inline-message success editor-feedback" role="status">{{ notice }}</p>
        <section v-for="{ milestone, snapshot } in data.metrics" :key="milestone" class="playback-row"
                 :aria-labelledby="'playback-day-' + milestone">
          <div class="publication-panel-heading">
            <div>
              <h3 :id="'playback-day-' + milestone">{{ dayNames[milestone] }}</h3>
              <p v-if="snapshot" class="playback-status">
                <time :datetime="snapshot.observed_at">{{ displayTime(snapshot.observed_at) }}（北京）</time>
                <span>{{ sourceNames[snapshot.source] ?? snapshot.source }}</span>
              </p>
              <p v-else class="playback-status">待回填</p>
            </div>
            <button v-if="data.video && canWrite" :id="'playback-action-' + milestone" type="button" class="button secondary"
                    :aria-expanded="editing === milestone" :disabled="busy || editing === milestone"
                    @click="openEditor(milestone)">{{ snapshot ? '更正' : '回填' }}{{ dayNames[milestone] }}</button>
          </div>
          <dl v-if="snapshot" class="publication-facts playback-facts">
            <div v-for="(label, key) in numberFields" :key="key"><dt>{{ label }}</dt><dd>{{ showCount(snapshot[key]) }}</dd></div>
            <div><dt>完播率</dt><dd>{{ snapshot.completion_rate == null ? '未提供' : showRate(snapshot.completion_rate) + '%' }}</dd></div>
          </dl>
          <form v-if="editing === milestone" class="publication-form playback-form" @submit.prevent="savePlayback">
            <p v-if="error" role="alert" class="inline-message error publication-wide">{{ error }}</p>
            <label>观察时间（北京 {{ observationDate }}）<input type="datetime-local" :min="observationDate + 'T00:00:00'" :max="observationDate + 'T23:59:59'" step="1" :id="'playback-observed-' + milestone" v-model="playback.observed_at" required></label>
            <label v-for="(label, key) in numberFields" :key="key">{{ label }}
              <input v-model="playback[key]" inputmode="numeric" pattern="[0-9]+" maxlength="19"></label>
            <label>完播率（%）<input v-model="playback.completion_rate" inputmode="decimal" type="number" min="0" max="100" step="0.001"></label>
            <div class="publication-wide editor-actions">
              <button type="submit" class="button primary" :disabled="busy">{{ busy ? '正在保存…' : '保存' + dayNames[milestone] + '数据' }}</button>
              <button type="button" class="button secondary" :disabled="busy" @click="closeEditor">取消</button>
            </div>
          </form>
        </section>
      </section>
    </template>
  </section>
</template>
