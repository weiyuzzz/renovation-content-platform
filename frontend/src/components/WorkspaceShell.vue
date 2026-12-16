<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { connectionsEnabled, growthEnabled, environmentName, type Session } from '../api/workspace'

const props = defineProps<{ section: 'connections' | 'growth' | 'ips' | 'scripts' | 'schedule' | 'dashboard' | 'materials' | 'benchmark' | 'settings'; session: Session; signingOut: boolean; error: string }>()
const emit = defineEmits<{ logout: [] }>()
const location = window.location
const open = ref(false)
const desktop = window.matchMedia('(min-width: 901px)')
onMounted(() => desktop.addEventListener('change', closeMenu))
onUnmounted(() => desktop.removeEventListener('change', closeMenu))
const search = ref('')
const menuToggle = ref<HTMLButtonElement>()

function closeMenu() {
  if (!open.value) return
  search.value = ''
  open.value = false
  nextTick(() => menuToggle.value?.focus())
}
const sections = [
  { key: 'ips', text: 'IP 档案', url: '/ips' },
  { key: 'materials', text: '素材库', url: '/materials' },
  { key: 'scripts', text: '脚本工坊', url: '/scripts' },
  { key: 'topics', text: '选题池', url: '/topics' },
  { key: 'schedule', text: '排期日历', url: '/schedule' },
  { key: 'benchmark', text: '对标与选题', url: '/benchmark' },
  { key: 'dashboard', text: '运营看板', url: '/dashboard' },
  { key: 'growth', text: '投放与客资', url: '/growth' },
  { key: 'connections', text: '平台接入', url: '/connections' },
  { key: 'settings', text: '系统设置', url: '/settings/words' },
].filter(item => {
  const r = props.session.user.roles
  if (item.key === 'connections') return connectionsEnabled && r.operator
  return item.key === 'growth' ? growthEnabled && (r.operator || r.owner || r.advertiser || r.lead_staff)
    : r.operator || r.owner || r.author
})
const active = computed(() => location.pathname === '/topics' ? 'topics' : props.section)
const groups = [
  { name: '内容制作', keys: ['ips', 'materials', 'benchmark', 'topics', 'scripts', 'schedule'] },
  { name: '分析与经营', keys: ['dashboard', 'growth'] },
  { name: '管理', keys: ['connections', 'settings'] },
]
const navigation = computed(() => groups.map(group => ({
  name: group.name,
  items: group.keys.flatMap(key => sections.filter(item => item.key === key &&
    (item.text + item.url).toLowerCase().includes(search.value.trim().toLowerCase()))),
})).filter(group => group.items.length))
function toggle() {
  if (open.value) return closeMenu()
  open.value = true
  nextTick(() => (document.querySelector<HTMLElement>('.sidebar .nav-current') || document.querySelector<HTMLElement>('.sidebar .nav-entry'))?.focus())
}
function jump() {
  const first = navigation.value[0]?.items[0]
  if (first) location.assign(first.url)
}
</script>

<template>
  <div class="shell" @keydown.esc="closeMenu">
    <a href="#workspace-main" class="skip-link">跳到主要内容</a>
    <header class="topbar">
      <button ref="menuToggle" type="button" class="mobile-nav-toggle button secondary" aria-controls="workspace-navigation"
              :aria-expanded="open" @click="toggle">{{ open ? '关闭菜单' : '菜单' }}</button>
      <div class="breadcrumb" aria-label="当前位置"><span>工作台</span><span aria-hidden="true">/</span><strong>{{ sections.find(item => item.key === active)?.text }}</strong></div>
      <div class="topbar-account">
        <span class="environment">{{ environmentName }}</span>
        <div class="user-block">
          <strong>{{ Object.values(session.user.roles).join(' / ') }}</strong>
          <span>{{ session.user.username }}</span>
        </div>
        <button class="button subtle logout" type="button" :disabled="signingOut" @click="emit('logout')">
          {{ signingOut ? '退出中…' : '退出' }}
        </button>
      </div>
    </header>
    <button v-if="open" class="nav-shade" aria-label="收起导航" @click="closeMenu" tabindex="-1"></button>
    <aside class="sidebar" :class="{ 'menu-open': open }" id="workspace-navigation">
      <div class="sidebar-brand">
        <span class="brand-emblem" aria-hidden="true">筑</span>
        <span><strong>筑作</strong><small>家装内容运营</small></span>
      </div>
      <nav class="sidebar-nav" aria-label="后台导航">
        <input v-model="search" type="search" class="nav-search" placeholder="查找功能" aria-label="查找功能"
          @keydown.enter.prevent="jump" @keydown.esc.stop="search ? search = '' : closeMenu()">
        <p v-if="!navigation.length">未找到功能</p>
        <div v-for="group in navigation" :key="group.name">
          <p class="nav-label">{{ group.name }}</p>
          <a v-for="item in group.items" :key="item.key" :href="item.url" class="nav-entry"
           :class="{ 'nav-current': item.key === active }" :aria-current="item.key === active ? 'page' : undefined"
           @click="event => { if (item.key === active && (location.pathname === item.url || (location.pathname === '/' && item.key === 'ips'))) { event.preventDefault(); closeMenu() } }">{{ item.text }}</a>
        </div>
      </nav>
    </aside>
    <main :inert="open" id="workspace-main" class="workspace-main" tabindex="-1">
      <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
      <slot />
    </main>
  </div>
</template>
