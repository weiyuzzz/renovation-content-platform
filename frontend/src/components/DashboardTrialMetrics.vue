<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { TrialCoverage, TrialMetrics } from '../api/dashboard'

const props = defineProps<{ data: TrialMetrics }>()
const ipId = ref('')
const day = ref('')
const drilldown = ref<{ title: string; ids: string[]; showDecision?: boolean }>()
const selected = computed(() => props.data.ips.find(row => row.ip_id === ipId.value))
const daily = computed(() => selected.value?.daily.find(row => row.date === day.value))
const decisions = computed(() => new Map(selected.value?.videos.map(row => [row.plan_id, row])))
const detailHeading = ref<HTMLHeadingElement>()
const detailRows = computed(() => drilldown.value?.ids.map(id => ({
  id, ...props.data.details[id], decision: decisions.value.get(id),
})) ?? [])
const alerts = computed(() => selected.value?.daily.flatMap(row =>
  row.changes.filter(change => ['increase', 'decrease'].includes(change.status))) ?? [])

const labels = { published: '发布条数', views: '七日播放总量' }
const statusLabels = {
  comparable: '阈值内', incomplete: '日期未结束或播放覆盖不足',
  no_baseline: '前一日无发布样本', zero_baseline: '前一日为零，无法计算',
  increase: '上升预警', decrease: '下降预警',
}
const sourceLabels: Record<string, string> = { trial_file: '演练文件', trial_online: '演练只读采样', manual: '人工回填', seed: '模拟种子', mock: '模拟导入' }

function format(value: string) {
  const [integer = '0', fraction] = value.split('.')
  return BigInt(integer).toLocaleString('zh-CN') + (fraction ? '.' + fraction : '')
}

function coverage(row: TrialCoverage) {
  return row.published
    ? row.recorded + '/' + row.published + ' 条成片有值'
    : '暂无发布'
}

watch(drilldown, async value => {
  if (value) {
    await nextTick()
    detailHeading.value?.focus()
  }
})
watch(() => props.data, data => { ipId.value = data.ips[0]?.ip_id ?? '' }, { immediate: true })
watch(selected, row => {
  const latestAlert = row?.daily.filter(entry =>
    entry.changes.some(change => ['increase', 'decrease'].includes(change.status))).at(-1)
  day.value = latestAlert?.date ?? row?.daily.at(-1)?.date ?? ''
  drilldown.value = undefined
}, { immediate: true })
</script>

<template>
  <section class="directory-surface dashboard-panel" aria-labelledby="trial-metrics-title">
    <div class="dashboard-panel-header">
      <h2 id="trial-metrics-title">均播、爆款与日环比</h2>
      <span class="dashboard-rule-label">开发试算 · 口径待确认</span>
    </div>
    <p v-if="!selected" class="dashboard-empty">没有可查看的 IP。</p>
    <template v-else>
      <div class="dashboard-capacity-controls">
        <div>
          <label for="trial-metrics-ip">指标 IP</label>
          <select id="trial-metrics-ip" v-model="ipId">
            <option v-for="row in data.ips" :key="row.ip_id" :value="row.ip_id">{{ row.ip_name }}</option>
          </select>
        </div>
        <p class="dashboard-period">{{ alerts.length }} 条日环比预警</p>
      </div>
      <dl class="dashboard-playback">
        <div>
          <dt>IP 七日均播</dt>
          <dd>{{ selected.average === null ? '待判定' : format(selected.average) }}</dd>
          <dd class="dashboard-coverage">{{ coverage(selected) }}</dd>
          <dd v-if="selected.sources.length" class="dashboard-coverage">
            {{ selected.sources.map(source => sourceLabels[source] ?? source).join('、') }}
          </dd>
          <dd><button type="button" class="button secondary" :disabled="!selected.published"
                      @click="drilldown = { title: 'IP 均播成片', ids: selected.plan_ids }">查看均播成片</button></dd>
        </div>
        <div>
          <dt>已识别爆款</dt>
          <dd>{{ selected.evaluated ? selected.breakouts + ' 条' : '待判定' }}</dd>
          <dd class="dashboard-coverage">{{ selected.evaluated }}/{{ selected.published }} 条已判定</dd>
          <dd><button type="button" class="button secondary" :disabled="!selected.published"
                      @click="drilldown = { title: '爆款判定明细', ids: selected.plan_ids, showDecision: true }">查看判定明细</button></dd>
        </div>
      </dl>
      <details v-if="selected.accounts.length" class="dashboard-daily">
        <summary>查看各抖音账号均播</summary>
        <ul class="dashboard-queue">
          <li v-for="account in selected.accounts" :key="account.account_id">
            <button type="button" class="button secondary"
                    @click="drilldown = { title: account.handle + ' 均播成片', ids: account.plan_ids }">{{ account.handle }}</button>
            <span>{{ account.average === null ? '待判定' : format(account.average) }} · {{ coverage(account) }}
              · {{ account.sources.map(source => sourceLabels[source] ?? source).join('、') || '暂无来源' }}</span>
          </li>
        </ul>
      </details>
      <div v-if="daily" class="dashboard-capacity-controls">
        <div>
          <label for="trial-metrics-day">日环比日期</label>
          <select id="trial-metrics-day" v-model="day" @change="drilldown = undefined">
            <option v-for="row in selected.daily" :key="row.date" :value="row.date">
              {{ row.date }}{{ row.changes.some(change => ['increase', 'decrease'].includes(change.status)) ? ' · 预警' : '' }}
            </option>
          </select>
        </div>
      </div>
      <template v-if="daily">
        <ul class="dashboard-queue">
          <li v-for="change in daily.changes" :key="change.metric">
            <strong>{{ labels[change.metric] }}</strong>
            <span :class="{ 'dashboard-warning': change.status === 'increase' || change.status === 'decrease' }">
              {{ statusLabels[change.status] }}<template v-if="change.change_pct !== null"> · {{ change.change_pct }}%</template>
              · {{ change.previous === null ? '—' : format(change.previous) }} → {{ change.current === null ? '—' : format(change.current) }}
            </span>
          </li>
        </ul>
        <p class="dashboard-detail-note">
          <button type="button" class="button secondary" :disabled="!daily.previous_plan_ids.length"
                  @click="drilldown = { title: '环比前一日成片', ids: daily.previous_plan_ids }">前一日成片</button>
          <button type="button" class="button secondary" :disabled="!daily.current_plan_ids.length"
                  @click="drilldown = { title: '环比所选日成片', ids: daily.current_plan_ids }">所选日成片</button>
        </p>
      </template>
      <section v-if="drilldown" class="dashboard-daily" aria-label="指标成片明细" aria-live="polite">
        <h3 ref="detailHeading" tabindex="-1">{{ drilldown.title }}</h3>
        <ul class="dashboard-queue">
          <li v-for="row in detailRows" :key="row.id">
            <a :href="'/schedule/' + row.id">{{ row.title }}</a>
            <span>七日播放 {{ row.views == null ? '无有效值' : format(row.views) }}
              <template v-if="drilldown.showDecision">
                · {{ row.decision?.is_breakout == null ? '待判定' : row.decision?.is_breakout ? '爆款' : '未达阈值' }}
                · 基线 {{ row.decision?.baseline_samples }} 条
                <template v-if="row.decision?.baseline_median"> · 中位数 {{ format(row.decision.baseline_median) }}</template>
              </template>
            </span>
          </li>
        </ul>
      </section>
      <details class="dashboard-daily dashboard-capacity-rules">
        <summary>查看试算口径</summary>
        <p>按北京时间实际发布日归属。七日快照须在发布日后的第七个自然日观察。均播按播放总量除以发布条数，覆盖完整才显示。</p>
        <p>爆款对比同账号前 30 个自然日的七日播放中位数，至少 {{ data.breakout_min_samples }} 条且基线大于零，达到 {{ data.breakout_multiplier }} 倍触发。仅采用发布时已有观察值。</p>
        <p>日环比对比相邻自然日，偏离达到 ±{{ data.alert_threshold_pct }}% 时提示。发布日结束后才比较条数。七日播放要求两日观察窗口结束且回填完整。</p>
      </details>
    </template>
  </section>
</template>
