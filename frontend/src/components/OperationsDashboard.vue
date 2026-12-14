<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref } from 'vue'
import { states, type Milestone } from '../api/content'
import { milestones, milestoneNames, readDashboard, type Dashboard, type DashboardItem } from '../api/dashboard'
import DashboardOperations from './DashboardOperations.vue'
import DashboardTrialMetrics from './DashboardTrialMetrics.vue'
import { ApiError, errorMessage } from '../api/workspace'

const alerts = computed(() => data.value?.trial_metrics.ips.flatMap(ip =>
  ip.daily.flatMap(day => day.changes.filter(c => ['increase', 'decrease'].includes(c.status))
    .map(change => ({ ip, day, change })))).sort((a, b) => b.day.date.localeCompare(a.day.date)) ?? [])
const DashboardTrend = defineAsyncComponent(() => import('./DashboardTrend.vue'))
const emit = defineEmits<{ sessionExpired: [] }>()
const beijing = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
})
const beijingTime = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
const now = new Date()
const today = beijing.format(now)
const weekStart = beijing.format(new Date(now.getTime() - 6 * 86_400_000))
const params = new URL(location.href).searchParams
const start = ref(params.get('start') || weekStart)
const end = ref(params.get('end') || today)
const ip = ref(params.get('ip_id') || '')
const data = ref<Dashboard>()
const ips = ref<Dashboard['ips']>([])
const appliedIpId = ref('')
const error = ref('')
const loading = ref(true)
const currentPage = ref(1)
const detailTitle = ref<HTMLHeadingElement>()
const pageSize = 10
const period = computed(() => {
  if (!data.value) return ''
  const { start, end } = data.value
  return start === end ? start : start + ' 至 ' + end
})
const pageCount = computed(() => Math.ceil((data.value?.items.length ?? 0) / pageSize))
const rows = computed(() => data.value?.items.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize) ?? [])
const appliedIp = computed(() => ips.value.find(item => item.id === appliedIpId.value)?.canonical_name)
const number = (value: string) => BigInt(value).toLocaleString('zh-CN')
let pending: AbortController | undefined

function formatDateTime(value: string) {
  return beijingTime.format(new Date(value))
}
function playbackText(item: DashboardItem, day: Milestone) {
  const snapshot = item.playback[day]
  if (!item.published_at) return '—'
  if (!snapshot) return '待回填'
  return snapshot.views === null ? '未提供' : number(snapshot.views)
}
async function load() {
  pending?.abort()
  const request = new AbortController()
  pending = request
  loading.value = true
  error.value = ''
  const selected = { start: start.value, end: end.value, ip: ip.value }
  try {
    const result = await readDashboard(selected.start, selected.end, selected.ip, request.signal)
    if (request.signal.aborted) return
    ips.value = result.ips
    currentPage.value = 1
    const url = new URL(location.href)
    url.searchParams.set('start', selected.start)
    url.searchParams.set('end', selected.end)
    if (selected.ip) url.searchParams.set('ip_id', selected.ip)
    else url.searchParams.delete('ip_id')
    history.replaceState(null, '', url)
    appliedIpId.value = selected.ip
    data.value = result
  } catch (failure) {
    if (request.signal.aborted) return
    data.value = undefined
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else error.value = errorMessage(failure)
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

function changePage(page: number) {
  currentPage.value = page
  detailTitle.value?.focus()
}

onMounted(load)
onUnmounted(() => pending?.abort())
</script>

<template>
  <section class="content-area dashboard" aria-labelledby="dashboard-title">
    <header class="directory-heading">
      <div>
        <h1 id="dashboard-title">运营总看板</h1>
        <p class="page-description">查看排期、实际发布和成片播放数据。日期以北京时间为准。</p>
      </div>
    </header>

    <form class="directory-surface dashboard-filter" aria-label="筛选运营数据" @submit.prevent="load">
      <div class="dashboard-ip-filter">
        <label for="dashboard-ip">发布 IP</label>
        <select id="dashboard-ip" v-model="ip">
          <option value="">全部可见 IP</option>
          <option v-if="ip && !ips.some(item => item.id === ip)" :value="ip">当前所选 IP</option>
          <option v-for="item in ips" :key="item.id" :value="item.id">{{ item.canonical_name }}</option>
        </select>
      </div>
      <label>开始日期<input v-model="start" type="date" required></label>
      <label>结束日期<input v-model="end" type="date" :min="start" required></label>
      <button type="submit" class="button primary" :disabled="loading">{{ loading ? '查询中…' : '查询' }}</button>
    </form>
    <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
    <p v-else-if="loading" class="table-state" role="status">正在读取运营数据…</p>

    <template v-else-if="data">
      <section v-if="alerts.length" class="directory-surface dashboard-panel" aria-label="异常预警">
        <h2>异常预警 · {{ alerts.length }} 条</h2>
        <details v-for="{ ip, day, change } in alerts" :key="ip.ip_id + day.date + change.metric">
          <summary style="cursor:pointer;color:#a23532;padding:8px 0">{{ day.date }} · {{ ip.ip_name }} ·
            {{ change.metric === 'views' ? '七日播放' : '发布条数' }}
            {{ change.status === 'increase' ? '+' : '' }}{{ change.change_pct }}%</summary>
          <p v-for="group in [{label:'前一日',ids:day.previous_plan_ids,total:change.previous},
                               {label:'当日',ids:day.current_plan_ids,total:change.current}]" :key="group.label">
            {{ group.label }}（{{ group.total }}）
            <a v-for="id in group.ids" :key="id" :href="'/schedule/' + id">
              {{ data.trial_metrics.details[id]?.title }}　
            </a>
          </p>
        </details>
      </section>
      <section class="directory-surface dashboard-panel" aria-labelledby="overview-title">
        <div class="dashboard-panel-header">
          <h2 id="overview-title">周期概览</h2>
          <p class="dashboard-period">{{ period }} · {{ appliedIp ?? '全部可见 IP' }}</p>
        </div>
        <dl class="dashboard-totals">
          <div><dt>排期</dt><dd>{{ data.planned }}<small> 条</small></dd></div>
          <div><dt>实际发布</dt><dd>{{ data.published }}<small> 条</small></dd></div>
          <div><dt><a href="#pending-title">当前待审核</a></dt><dd>{{ data.pending_reviews.length }}<small> 条</small></dd></div>
        </dl>
        <dl class="dashboard-playback">
          <div v-for="slot in data.playback" :key="slot.milestone">
            <dt>{{ milestoneNames[slot.milestone] }}播放</dt>
            <dd>{{ slot.views === null ? '—' : number(slot.views) }}</dd>
            <dd class="dashboard-coverage">{{ data.published ? slot.recorded + ' / ' + data.published + ' 条成片有值' : '暂无发布' }}</dd>
          </div>
        </dl>
        <p class="dashboard-note">播放量归入实际发布日。三个节点分别汇总已回填的播放量。</p>
      </section>

      <DashboardTrialMetrics :data="data.trial_metrics" />

      <DashboardOperations :data="data" />

      <section class="directory-surface dashboard-panel" aria-labelledby="trend-title">
        <div class="dashboard-panel-header">
          <h2 id="trend-title">排期与发布趋势</h2>
          <div v-if="data.planned || data.published" class="dashboard-legend" aria-hidden="true">
            <span class="dashboard-legend-planned">排期</span><span class="dashboard-legend-published">发布</span>
          </div>
        </div>
        <template v-if="data.planned || data.published">
          <DashboardTrend :days="data.days" :class="{ 'dashboard-chart-single': data.days.length === 1 }" />
          <details class="dashboard-daily">
            <summary>查看按日数据</summary>
            <table class="dashboard-table">
              <caption class="sr-only">每日排期和实际发布数量</caption>
              <thead><tr><th scope="col">日期</th><th scope="col">排期</th><th scope="col">发布</th></tr></thead>
              <tbody><tr v-for="day in data.days" :key="day.date"><th scope="row">{{ day.date }}</th><td>{{ day.planned }}</td><td>{{ day.published }}</td></tr></tbody>
            </table>
          </details>
        </template>
        <p v-else class="dashboard-empty">所选范围内暂无排期或发布记录。</p>
      </section>

      <section class="directory-surface dashboard-panel" aria-labelledby="detail-title">
        <div class="dashboard-panel-header">
          <h2 id="detail-title" ref="detailTitle" tabindex="-1">排期与发布明细</h2>
          <p class="dashboard-period">共 {{ data.items.length }} 条</p>
        </div>
        <p v-if="!rows.length" class="dashboard-empty">没有符合筛选条件的记录。</p>
        <template v-else>
          <p class="dashboard-detail-note">计划或实际发布时间在所选范围内的记录均可查看。</p>
          <table class="dashboard-table dashboard-detail" role="table">
            <caption class="sr-only">排期、发布及成片播放明细</caption>
            <thead role="rowgroup"><tr role="row">
              <th scope="col" role="columnheader">脚本与 IP</th>
              <th scope="col" role="columnheader">计划时间</th>
              <th scope="col" role="columnheader">实际发布</th>
              <th v-for="day in milestones" :key="day" scope="col" role="columnheader">{{ milestoneNames[day] }}播放</th>
            </tr></thead>
            <tbody role="rowgroup"><tr v-for="item in rows" :key="item.plan_id" role="row">
              <th scope="row" role="rowheader">
                <a :href="'/schedule/' + item.plan_id">{{ item.title }}</a>
                <small>{{ item.ip_name }} · v{{ item.version_no }} · {{ states[item.status] }}</small>
              </th>
              <td role="cell"><span class="dashboard-mobile-label" aria-hidden="true">计划时间</span>{{ formatDateTime(item.scheduled_at) }}</td>
              <td role="cell"><span class="dashboard-mobile-label" aria-hidden="true">实际发布</span>{{ item.published_at ? formatDateTime(item.published_at) : '待发布' }}</td>
              <td v-for="day in milestones" :key="day" class="dashboard-views" role="cell">
                <span class="dashboard-mobile-label" aria-hidden="true">{{ milestoneNames[day] }}播放</span>{{ playbackText(item, day) }}
              </td>
            </tr></tbody>
          </table>
          <nav v-if="pageCount > 1" class="dashboard-pages" aria-label="明细分页">
            <button type="button" class="button secondary" :disabled="currentPage === 1" @click="changePage(currentPage - 1)">上一页</button>
            <span aria-live="polite">第 {{ currentPage }} / {{ pageCount }} 页</span>
            <button type="button" class="button secondary" :disabled="currentPage === pageCount" @click="changePage(currentPage + 1)">下一页</button>
          </nav>
        </template>
      </section>
    </template>
  </section>
</template>
