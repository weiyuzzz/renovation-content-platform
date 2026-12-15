<script setup lang="ts">
import { computed } from 'vue'

export type Point = {day:string; cost:string|null; forms:number|null; form_cost:string|null; alert:boolean|null}
const props = defineProps<{ points:Point[]; limit:string|null }>()
const peak = computed(() => Math.max(...props.points.map(p => Number(p.cost))))
const warnings = computed(() => props.points.filter(p => p.alert))
const recorded = computed(() => props.points.filter(p => p.cost !== null).length)
const height = (value:string|null) => peak.value ? 100 * Number(value) / peak.value + '%' : '0%'
</script>

<template>
  <section>
    <h3>每日消耗趋势</h3>
    <p class="page-description">{{ points.length }} 天中已录入 {{ recorded }} 天。斜纹为缺少记录，横线为已登记零消耗。</p>
    <template v-if="recorded">
      <div class="trend" aria-hidden="true">
        <div v-for="p in points" :key="p.day" :title="p.day + (p.cost === null ? ' 未录入' : ' ¥'+p.cost)"
          :class="{missing:p.cost===null, warning:p.alert, zero:p.cost!==null && !Number(p.cost)}">
          <span :style="{height:height(p.cost)}"></span>
        </div>
      </div>
      <div class="axis"><span>{{ points[0]?.day }}</span><span>{{ points.at(-1)?.day }}</span></div>
    </template>
    <p v-if="limit" role="status">表单成本超过 ¥{{ limit }} 的有 {{ warnings.length }} 天，按未舍入成本比较。无表单的日期不参与。</p>
    <p v-else class="page-description">输入表单成本上限后查询可试算预警，仅在当前页面显示。</p>
    <div v-if="warnings.length" class="warnings">
      <p v-for="p in warnings" :key="p.day">{{ p.day }} · 表单成本 ¥{{ p.form_cost }} · 超出试算上限</p>
    </div>
    <details v-if="recorded">
      <summary>查看每日消耗与表单成本</summary>
      <div class="rows">
        <p v-for="p in points" :key="p.day">
          {{ p.day }} · {{ p.cost === null ? '未录入' : '¥'+p.cost+' · '+p.forms+' 张表单 · 每张 '+(p.form_cost ? '¥'+p.form_cost : '—') }}
        </p>
      </div>
    </details>
  </section>
</template>

<style scoped>
.trend {display:flex; height:104px; margin:16px 0 6px; border-bottom:1px solid #c9d7df}
.trend div {flex:1; display:flex; justify-content:center; align-items:flex-end}
.trend .missing {background:repeating-linear-gradient(135deg,#f4f7fa 0 4px,#e5edf3 4px 6px)}
.trend span {width:86%; max-width:60px; background:#416584}
.trend .zero span {min-height:3px}
.trend .warning span {background:#985420}
.axis {display:flex; justify-content:space-between; color:#536677; font-size:13px}
.rows,.warnings {max-height:260px; overflow:auto; font-size:14px}
.warnings {background:#fff6e8; padding:0 12px; color:#764117}
</style>
