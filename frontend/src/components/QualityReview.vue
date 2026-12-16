<script setup lang="ts">
defineProps<{ report: { passed: number; items: { label: string; detail: string; passed: boolean }[] } }>()
</script>
<template>
  <div class="quality">
    <strong>规则检查 {{ report.passed }} / {{ report.items.length }} 项通过</strong>
    <p v-for="item in report.items" :key="item.label" :class="{ attention: !item.passed }">
      {{ item.passed ? '通过' : '待核对' }} · {{ item.label }}　{{ item.detail }}
    </p>
  </div>
</template>
<style scoped>
.quality { font-variant-numeric: tabular-nums; font-size: 14px; }
.quality p { margin: 4px 0; color: var(--muted); }
.quality .attention { color: #874505; font-weight: 600; }
</style>
