<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { init, use, type ECharts } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import type { DayCounts } from '../api/dashboard'

use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])

const props = defineProps<{ days: DayCounts[] }>()
const host = ref<HTMLDivElement>()
let chart: ECharts | undefined
let observer: ResizeObserver | undefined

function render() {
  chart?.setOption({
    animation: false,
    color: ['#7591ad', '#284762'],
    grid: { left: 36, right: 14, top: 16, bottom: 35 },
    tooltip: { trigger: 'axis', confine: true, axisPointer: { type: 'shadow' } },
    xAxis: {
      type: 'category', data: props.days.map(day => day.date),
      axisLabel: { formatter: (date: string) => date.slice(5), color: '#506174', hideOverlap: true },
      axisLine: { lineStyle: { color: '#a1b0bf' } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value', minInterval: 1,
      axisLabel: { color: '#506174' }, splitLine: { lineStyle: { color: '#e5ebf0' } },
    },
    series: [
      { name: '排期', type: 'bar', data: props.days.map(day => day.planned), barMaxWidth: 20 },
      { name: '发布', type: 'bar', data: props.days.map(day => day.published), barMaxWidth: 20 },
    ],
  })
}

onMounted(() => {
  if (!host.value) return
  chart = init(host.value)
  render()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(host.value)
})

watch(() => props.days, render)
onUnmounted(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<template>
  <div ref="host" class="dashboard-chart" aria-hidden="true"></div>
</template>
