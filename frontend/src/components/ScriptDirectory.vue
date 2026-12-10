<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { contentApi, states, type IpOption, type ScriptRow, type State } from '../api/content'
import { ApiError, errorMessage, type Session } from '../api/workspace'

defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const items = ref<ScriptRow[]>([])
const ips = ref<IpOption[]>([])
const query = ref('')
const selected = ref<State | ''>('')
const ip = ref('')
const loading = ref(true)
const error = ref('')
let loadId = 0

async function load() {
  const id = ++loadId
  loading.value = true
  error.value = ''
  try {
    const response = await contentApi.list({ q: query.value, status: selected.value, ip_id: ip.value })
    if (id === loadId) {
      ips.value = response.ips
      items.value = response.items
    }
  } catch (failure) {
    if (id !== loadId) return
    if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
    else error.value = errorMessage(failure)
  } finally {
    if (id === loadId) loading.value = false
  }
}
onMounted(load)
</script>

<template>
  <section class="content-area" aria-labelledby="scripts-title">
    <header class="directory-heading">
      <div><h1 id="scripts-title">脚本工坊</h1><p class="page-description">编写标准脚本，完成合规校验和审核定稿。</p></div>
      <a v-if="session.user.roles.operator || session.user.roles.author" class="button primary" href="/scripts/new">新建脚本</a>
    </header>
    <div class="directory-surface">
      <form class="content-filters" @submit.prevent="load">
        <label>所属 IP<select v-model="ip" @change="load"><option value="">全部 IP</option>
          <option v-for="item in ips" :key="item.id" :value="item.id">{{ item.canonical_name }}</option></select></label>
        <label>状态<select v-model="selected" @change="load"><option value="">全部状态</option>
          <option v-for="(label, key) in states" :key="key" :value="key">{{ label }}</option></select></label>
        <label class="script-search">脚本名称<input v-model="query" type="search" placeholder="输入标题"></label>
        <button type="submit" class="button secondary">搜索</button>
      </form>
      <p v-if="loading" class="table-state" role="status">正在读取脚本…</p>
      <div v-else-if="error" class="table-state"><p role="alert">{{ error }}</p><button class="button secondary" @click="load">重试</button></div>
      <p v-else-if="!items.length" class="table-state">没有符合当前条件的脚本。</p>
      <table v-else class="profile-table script-table">
        <thead><tr><th scope="col">脚本标题</th><th scope="col">所属 IP</th><th scope="col">状态</th><th scope="col">当前版本</th></tr></thead>
        <tbody><tr v-for="item in items" :key="item.id">
          <td><a class="script-row-link" :href="'/scripts/' + item.id">{{ item.title }}</a></td>
          <td>{{ item.ip_name }}</td>
          <td><span class="status" :data-status="item.status">{{ states[item.status] }}</span></td>
          <td>{{ item.current_version_no ? 'v' + item.current_version_no : '—' }}</td>
        </tr></tbody>
      </table>
      <footer v-if="!loading && !error" class="directory-footer" aria-live="polite">显示 {{ items.length }} 条脚本</footer>
    </div>
  </section>
</template>
