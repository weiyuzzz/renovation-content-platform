<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElAlert, ElButton } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import { checkApiHealth } from './api/health'

const status = ref<'checking' | 'connected' | 'failed'>('checking')

async function checkConnection() {
  status.value = 'checking'

  try {
    await checkApiHealth()
    status.value = 'connected'
  } catch {
    status.value = 'failed'
  }
}

onMounted(checkConnection)
</script>

<template>
  <main>
    <h1>家装多 IP 内容投放管理平台</h1>
    <h2>前后端连通性</h2>
    <div aria-live="polite">
      <p v-if="status === 'checking'">正在检查 API…</p>
      <ElAlert
        v-else-if="status === 'connected'"
        title="API 已连接"
        type="success"
        :closable="false"
      />
      <ElAlert
        v-else
        title="无法连接 API"
        type="error"
        :closable="false"
      />
    </div>
    <ElButton :disabled="status === 'checking'" @click="checkConnection">重新检查</ElButton>
  </main>
</template>

<style>
body {
  margin: 0;
  background: #f7f8fa;
  color: #1f2937;
  font-family: system-ui, sans-serif;
}

main {
  max-width: 40rem;
  margin: 3rem auto;
  padding: 1.5rem;
  background: white;
  border: 1px solid #e5e7eb;
  border-radius: 0.75rem;
}

h1 {
  margin-top: 0;
  font-size: 1.5rem;
}

h2 {
  font-size: 1rem;
}

.el-button {
  margin-top: 1rem;
}

@media (max-width: 44rem) {
  main {
    margin: 1rem;
  }
}
</style>
