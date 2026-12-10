<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { milestoneNames, type Dashboard } from '../api/dashboard'

const props = defineProps<{ data: Dashboard }>()
const weekStart = ref('')
const allCapacityRows = ref(false)
const week = computed(() => props.data.capacity.find(entry => entry.start === weekStart.value))
const alertCount = computed(() => week.value?.rows.filter(row => row.below_minimum || row.below_attainment).length ?? 0)
const capacityRows = computed(() => allCapacityRows.value ? week.value?.rows : week.value?.rows.slice(0, 4))
const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 2 })
const number = (value: string) => BigInt(value).toLocaleString('zh-CN')

watch(() => props.data.capacity, weeks => {
  weekStart.value = (weeks.filter(entry => entry.complete).at(-1) ?? weeks.at(-1))?.start ?? ''
}, { immediate: true })
watch(weekStart, () => { allCapacityRows.value = false })
</script>

<template>
  <section class="directory-surface dashboard-panel" aria-labelledby="pending-title">
    <div class="dashboard-panel-header">
      <h2 id="pending-title" tabindex="-1">待审核脚本</h2>
      <p class="dashboard-period">当前 {{ data.pending_reviews.length }} 条 · 随 IP 筛选</p>
    </div>
    <p v-if="!data.pending_reviews.length" class="dashboard-empty">当前没有待审核脚本。</p>
    <ul v-else class="dashboard-queue">
      <li v-for="script in data.pending_reviews" :key="script.id">
        <a :href="'/scripts/' + script.id">{{ script.title }}</a>
        <span>{{ script.ip_name }}<template v-if="script.current_version_no"> · v{{ script.current_version_no }}</template></span>
      </li>
    </ul>
  </section>

  <section class="directory-surface dashboard-panel" aria-labelledby="capacity-title">
    <div class="dashboard-panel-header">
      <h2 id="capacity-title">产能预警</h2>
      <span class="dashboard-rule-label">开发试算 · 口径待确认</span>
    </div>
    <div v-if="data.capacity.length && data.comparison.length" class="dashboard-capacity-controls">
      <div>
        <label for="capacity-week">统计周</label>
        <select id="capacity-week" v-model="weekStart">
          <option v-for="entry in data.capacity" :key="entry.start" :value="entry.start">
            {{ entry.start }} 至 {{ entry.end }}{{ entry.complete ? '' : '（暂不判定）' }}
          </option>
        </select>
      </div>
      <p class="dashboard-period" aria-live="polite">
        {{ week?.complete ? alertCount + ' 个 IP 有产能提示' : '仅显示所选区间计数。完整且已结束的周才判定。' }}
      </p>
    </div>
    <details v-if="data.comparison.length" class="dashboard-daily dashboard-capacity-rules">
      <summary>查看试算口径</summary>
      <p>北京时间周一至周日。周下限先按排期条数对比当前 IP 档案设置，达成率按实际发布条数 ÷ 周排期条数，低于 80% 提示。完整且已结束的周才判定，零排期、未设下限或暂停时显示对应原因。正式周口径、补录归属、历史下限和暂停期间规则待确认。</p>
    </details>
    <p v-if="!week?.rows.length" class="dashboard-empty">没有可查看的 IP 产能记录。</p>
    <table v-else class="dashboard-table dashboard-detail dashboard-capacity" role="table">
      <caption class="sr-only">各 IP 的周排期下限和发布达成率</caption>
      <thead role="rowgroup"><tr role="row">
        <th role="columnheader" scope="col">发布 IP</th>
        <th role="columnheader" scope="col">周排期 / 下限</th>
        <th role="columnheader" scope="col">实际发布 / 排期</th>
        <th role="columnheader" scope="col">达成率</th>
      </tr></thead>
      <tbody role="rowgroup"><tr v-for="row in capacityRows" :key="row.ip_id" role="row">
        <th role="rowheader" scope="row">{{ row.ip_name }}
          <small v-if="row.status === 'paused'">暂停中 · 暂不判定</small>
        </th>
        <td role="cell">
          <span class="dashboard-mobile-label" aria-hidden="true">周排期 / 下限</span>
          {{ row.planned }} / {{ row.weekly_minimum ?? '未设' }}
          <small v-if="row.below_minimum" class="dashboard-warning">低于周下限</small>
        </td>
        <td role="cell">
          <span class="dashboard-mobile-label" aria-hidden="true">实际发布 / 排期</span>
          {{ row.published }} / {{ row.planned }}
        </td>
        <td role="cell">
          <span class="dashboard-mobile-label" aria-hidden="true">达成率</span>
          {{ row.below_attainment !== null ? percent.format(row.published / row.planned) : row.status === 'evaluated' ? '无排期' : '暂不判定' }}
          <small v-if="row.below_attainment" class="dashboard-warning">低于 80%</small>
        </td>
      </tr></tbody>
    </table>
    <div v-if="week && week.rows.length > 4" class="dashboard-capacity-more">
      <button class="button secondary" type="button" :aria-expanded="allCapacityRows"
              @click="allCapacityRows = !allCapacityRows">
        {{ allCapacityRows ? '收起其余 IP' : '显示其余 ' + (week.rows.length - 4) + ' 个 IP' }}
      </button>
    </div>
  </section>

  <section class="directory-surface dashboard-panel" aria-labelledby="comparison-title">
    <div class="dashboard-panel-header">
      <h2 id="comparison-title">IP 对比</h2>
      <p class="dashboard-period">{{ data.comparison.length }} 个 IP · 按当前筛选周期</p>
    </div>
    <p v-if="!data.comparison.length" class="dashboard-empty">没有可查看的 IP。</p>
    <table v-else class="dashboard-table dashboard-detail" role="table">
      <caption class="sr-only">各 IP 的排期、发布与三个播放节点</caption>
      <thead role="rowgroup"><tr role="row">
        <th role="columnheader" scope="col">发布 IP</th><th role="columnheader" scope="col">排期</th>
        <th role="columnheader" scope="col">实际发布</th>
        <th v-for="(label, day) in milestoneNames" :key="day" role="columnheader" scope="col">{{ label }}播放</th>
      </tr></thead>
      <tbody role="rowgroup"><tr v-for="row in data.comparison" :key="row.ip_id" role="row">
        <th role="rowheader" scope="row">{{ row.ip_name }}</th>
        <td role="cell"><span class="dashboard-mobile-label" aria-hidden="true">排期</span>{{ row.planned }} 条</td>
        <td role="cell"><span class="dashboard-mobile-label" aria-hidden="true">实际发布</span>{{ row.published }} 条</td>
        <td v-for="slot in row.playback" :key="slot.milestone" role="cell" class="dashboard-views">
          <span class="dashboard-mobile-label" aria-hidden="true">{{ milestoneNames[slot.milestone] }}播放</span>
          <span>{{ slot.views === null ? '—' : number(slot.views) }}</span>
          <small v-if="row.published">{{ slot.recorded }}/{{ row.published }} 有值</small>
        </td>
      </tr></tbody>
    </table>
  </section>
</template>
