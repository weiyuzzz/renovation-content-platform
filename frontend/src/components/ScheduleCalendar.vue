<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { contentApi, states, type Calendar, type ScheduleItem } from '../api/content'
import { ApiError, errorMessage, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const tz = 'Asia/Shanghai'
const dayFormat = new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' })
const weekday = new Intl.DateTimeFormat('zh-CN', { timeZone: 'UTC', weekday: 'short' })
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
function shanghaiDay(value: Date) {
  const parts = new Map(dayFormat.formatToParts(value).map(part => [part.type, part.value]))
  return parts.get('year') + '-' + parts.get('month') + '-' + parts.get('day')
}
function dayShift(date: string, days: number) {
  const value = new Date(date + 'T00:00:00Z')
  value.setUTCDate(value.getUTCDate() + days)
  return value.toISOString().slice(0, 10)
}
function monday(date: string) {
  return dayShift(date, -((new Date(date + 'T00:00:00Z').getUTCDay() + 6) % 7))
}
const params = new URL(location.href).searchParams
const today = shanghaiDay(new Date())
const requestedDate = params.get('date')
const initialDate = requestedDate && Number.isFinite(Date.parse(requestedDate)) ? shanghaiDay(new Date(requestedDate)) : today
const start = ref(monday(initialDate))
const week = computed(() => Array.from({ length: 7 }, (_, i) => dayShift(start.value, i)))
const ending = computed(() => dayShift(start.value, 6))
const data = ref<Calendar>({ items: [], ips: [], candidates: [] })
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const loadError = ref('')
const notice = ref('')
const formOpen = ref(Boolean(params.get('version')))
const versionId = ref(params.get('version') || '')
const day = ref(initialDate)
const time = ref('09:00')
const dateInput = ref<HTMLInputElement>()
const versionInput = ref<HTMLSelectElement>()
const move = ref<ScheduleItem | null>(null)
const ipFilter = ref('')
const grabbed = ref('')
const canSchedule = computed(() => Boolean(props.session.user.roles.operator))
const canSave = computed(() => !loading.value && !loadError.value && !busy.value && (
  Boolean(move.value) || data.value.candidates.some(candidate => candidate.version_id === versionId.value)
))
const lanes = computed(() => data.value.ips.filter(ip => !ipFilter.value || ip.id === ipFilter.value))
const shown = computed(() => data.value.items.filter(item => !ipFilter.value || item.ip_id === ipFilter.value))
const onDay = (date: string, ip?: string) => shown.value.filter(item =>
  (!ip || item.ip_id === ip) && shanghaiDay(new Date(item.scheduled_at)) === date)
const readableTime = (value: string) => clock.format(new Date(value))
const ipName = (id: string) => data.value.ips.find(ip => ip.id === id)?.canonical_name ?? ''
let requestNumber = 0

function problem(failure: unknown) {
  if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
  else error.value = errorMessage(failure)
}
async function load() {
  const request = ++requestNumber
  loading.value = true
  loadError.value = ''
  try {
    const weekStart = start.value + 'T00:00:00+08:00'
    const weekEnd = dayShift(start.value, 7) + 'T00:00:00+08:00'
    const result = await contentApi.calendar(weekStart, weekEnd)
    if (request === requestNumber) data.value = result
  } catch (failure) {
    if (request !== requestNumber) return
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else if (failure instanceof ApiError && failure.status === 404) {
      loadError.value = '当前预览的后端缺少排期接口。请使用已更新的预览服务。'
    } else loadError.value = '无法读取排期。' + errorMessage(failure)
  } finally {
    if (request === requestNumber) loading.value = false
  }
}
async function showWeek(date: string) {
  if (!date || !Number.isFinite(Date.parse(date))) return
  start.value = monday(date)
  await load()
}

function startNew() {
  move.value = null
  error.value = ''
  if (!week.value.includes(day.value)) day.value = start.value
  formOpen.value = true
  void nextTick(() => versionInput.value?.focus())
}
function startMove(item: ScheduleItem) {
  move.value = item
  error.value = ''
  day.value = shanghaiDay(new Date(item.scheduled_at))
  time.value = readableTime(item.scheduled_at)
  formOpen.value = true
  nextTick(() => dateInput.value?.focus())
}
async function apply(item?: ScheduleItem, date = day.value, at = time.value) {
  if (busy.value || loading.value || loadError.value || !date || !at || (!item && !canSave.value)) return
  busy.value = true
  error.value = ''
  notice.value = ''
  const timestamp = date + 'T' + at + ':00+08:00'
  try {
    if (item) await contentApi.move(item, timestamp, props.session.csrf_token)
    else await contentApi.place(versionId.value, timestamp, props.session.csrf_token)
    formOpen.value = false
    move.value = null
    versionId.value = ''
    const url = new URL(location.href)
    url.searchParams.delete('version')
    url.searchParams.set('date', date)
    history.replaceState(null, '', url)
    await showWeek(date)
    notice.value = item ? '排期已调整。' : '排期已保存，并锁定定稿版本。'
  } catch (failure) { problem(failure) }
  finally { busy.value = false }
}

function drag(item: ScheduleItem, event: DragEvent) {
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', item.id)
  }
  grabbed.value = item.id
}
function drop(date: string, ip: string) {
  const plan = shown.value.find(item => item.id === grabbed.value && item.ip_id === ip && item.status === 'scheduled')
  grabbed.value = ''
  if (plan) void apply(plan, date, readableTime(plan.scheduled_at))
}

onMounted(load)
</script>

<template>
  <section class="content-area" aria-labelledby="calendar-title">
    <header class="directory-heading">
      <div><h1 id="calendar-title">排期日历</h1><p class="page-description">安排定稿脚本的发布时间，按 IP 查看每周计划。</p></div>
      <button v-if="canSchedule" class="button primary" type="button" :disabled="loading || Boolean(loadError) || busy" @click="startNew">新建排期</button>
    </header>
    <p v-if="notice" class="inline-message success editor-feedback" role="status">{{ notice }}</p>
    <p v-if="error" class="inline-message error editor-feedback" role="alert">{{ error }}</p>
    <div v-if="loadError" class="schedule-load-error editor-feedback">
      <p class="inline-message error" role="alert">{{ loadError }}</p>
      <button type="button" class="button secondary" @click="load">重新加载</button>
    </div>
    <form v-if="formOpen && canSchedule && !loading && !loadError" class="directory-surface schedule-form" @submit.prevent="apply(move ?? undefined)">
      <h2>{{ move ? '调整排期 · ' + move.title : '选择定稿脚本' }}</h2>
      <p v-if="!move && !data.candidates.length" class="schedule-form-hint">
        暂无可排期的脚本。请到<a href="/scripts">脚本工坊</a>完成审核定稿，并确认所属 IP 未暂停。
      </p>
      <template v-else>
        <div v-if="!move" class="schedule-candidate">
          <label for="schedule-version">定稿脚本</label>
          <select id="schedule-version" ref="versionInput" v-model="versionId" required>
            <option value="">选择脚本版本</option>
            <option v-for="entry in data.candidates" :key="entry.version_id" :value="entry.version_id">
              {{ entry.title }} · v{{ entry.version_no }} · {{ entry.ip_name }}
            </option>
          </select>
        </div>
        <label>排期日期<input ref="dateInput" type="date" v-model="day" required></label>
        <label>排期时间<input type="time" v-model="time" required></label>
      </template>
      <div class="schedule-form-actions">
        <button type="button" class="button secondary" :disabled="busy" @click="formOpen = false">取消</button>
        <button v-if="move || data.candidates.length" class="button primary" type="submit" :disabled="!canSave">{{ busy ? '正在保存…' : '保存排期' }}</button>
      </div>
    </form>

    <div class="directory-surface week-surface">
      <div class="week-toolbar">
        <div class="week-navigation" aria-label="周导航">
          <button type="button" class="button secondary" @click="showWeek(dayShift(start, -7))">上周</button>
          <button type="button" class="button secondary" @click="showWeek(today)">本周</button>
          <button type="button" class="button secondary" @click="showWeek(dayShift(start, 7))">下周</button>
        </div>
        <strong class="week-range">{{ start }} 至 {{ ending }}</strong>
        <label class="week-filter"><span class="sr-only">筛选 IP</span><select v-model="ipFilter">
          <option value="">全部 IP</option><option v-for="ip in data.ips" :key="ip.id" :value="ip.id">{{ ip.canonical_name }}</option>
        </select></label>
      </div>
      <p v-if="loading" role="status" class="table-state">正在读取排期…</p>
      <p v-else-if="loadError" class="table-state">排期日历暂不可用。</p>
      <p v-else-if="!lanes.length" class="table-state">没有可查看的 IP。</p>
      <template v-else>
        <div class="week-desktop">
          <table class="week-grid">
            <caption class="sr-only">每周排期，按 IP 分组，北京时间</caption>
            <thead><tr><th scope="col">发布账号</th><th v-for="date in week" :key="date" scope="col" :class="{ 'week-today': date === today }">
              {{ weekday.format(new Date(date + 'T00:00:00Z')) }}<span>{{ date.slice(5).replace('-', '/') }}</span></th></tr></thead>
            <tbody>
              <tr v-for="ip in lanes" :key="ip.id">
                <th scope="row">{{ ip.canonical_name }}
                  <span v-if="ip.status === 'paused'">已暂停</span>
                  <span v-else-if="ip.weekly_minimum !== null" :class="{ 'capacity-alert': shown.filter(item => item.ip_id === ip.id).length < ip.weekly_minimum }">
                    {{ shown.filter(item => item.ip_id === ip.id).length }}/{{ ip.weekly_minimum }} 条 · 周下限</span>
                </th>
                <td v-for="date in week" :key="date" :class="{ 'week-today': date === today }" @dragover.prevent @drop.prevent="drop(date, ip.id)">
                  <article v-for="item in onDay(date, ip.id)" :key="item.id" class="schedule-item"
                           :draggable="canSchedule && item.status === 'scheduled'" @dragstart="drag(item, $event)" @dragend="grabbed = ''">
                    <span>{{ readableTime(item.scheduled_at) }} · {{ states[item.status] }}</span>
                    <a :href="'/scripts/' + item.script_id">{{ item.title }}</a>
                    <div class="schedule-item-actions">
                      <button v-if="canSchedule && item.status === 'scheduled'" class="button link" type="button" @click="startMove(item)">改期</button>
                      <a v-if="item.status === 'published' || canSchedule" class="button link" :href="'/schedule/' + item.id">{{ item.status === 'published' ? '查看发布' : '登记发布' }}</a>
                    </div>
                  </article>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="week-mobile">
          <section v-for="date in week" :key="date" class="week-mobile-day">
            <h2>{{ date.slice(5).replace('-', '/') }} · {{ weekday.format(new Date(date + 'T00:00:00Z')) }}</h2>
            <p v-if="!onDay(date).length" class="page-description">当天暂无排期</p>
            <article v-for="item in onDay(date)" :key="item.id" class="schedule-item">
              <span>{{ readableTime(item.scheduled_at) }} · {{ ipName(item.ip_id) }} · {{ states[item.status] }}</span>
              <a :href="'/scripts/' + item.script_id">{{ item.title }} · v{{ item.version_no }}</a>
              <div class="schedule-item-actions">
                <button v-if="canSchedule && item.status === 'scheduled'" class="button link" type="button" @click="startMove(item)">改期</button>
                <a v-if="item.status === 'published' || canSchedule" class="button link" :href="'/schedule/' + item.id">{{ item.status === 'published' ? '查看发布' : '登记发布' }}</a>
              </div>
            </article>
          </section>
        </div>
      </template>
      <footer v-if="!loading && !loadError" class="directory-footer">本周 {{ shown.length }} 条 · 北京时间</footer>
    </div>
  </section>
</template>
