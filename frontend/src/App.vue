<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import LoginPage from './components/LoginPage.vue'
import WorkspaceShell from './components/WorkspaceShell.vue'
import ProfileDirectory from './components/ProfileDirectory.vue'
import ScriptDirectory from './components/ScriptDirectory.vue'
import ScriptEditor from './components/ScriptEditor.vue'
import PublicationDetail from './components/PublicationDetail.vue'
import OperationsDashboard from './components/OperationsDashboard.vue'
import MaterialsLibrary from './components/MaterialsLibrary.vue'
import BenchmarkWorkspace from './components/BenchmarkWorkspace.vue'
import SettingsWorkspace from './components/SettingsWorkspace.vue'
import ScheduleCalendar from './components/ScheduleCalendar.vue'
import GrowthWorkspace from './components/GrowthWorkspace.vue'
import Connections from './components/Connections.vue'
import { connectionsEnabled, growthEnabled, loadRuntime, errorMessage, workspace, type Session } from './api/workspace'

const path = ref(location.pathname)
const publicationId = computed(() => path.value.startsWith('/schedule/') ? path.value.split('/')[2] : undefined)
const mode = computed(() => {
  const r = session.value?.user.roles
  if (connectionsEnabled && r?.operator && path.value === '/connections') return 'connections'
  if (growthEnabled && (path.value === '/growth' || (r && !r.operator && !r.owner && !r.author))) return 'growth'
  if (path.value === '/benchmark' || path.value === '/topics') return 'benchmark'
  if (path.value.startsWith('/settings/')) return 'settings'
  if (path.value === '/materials') return 'materials'
  if (path.value === '/dashboard') return 'dashboard'
  if (path.value === '/schedule' || publicationId.value) return 'schedule'
  return path.value.startsWith('/scripts') ? 'scripts' : 'ips'
})
const settingsView = computed(() => path.value.endsWith('/users') ? 'users' : path.value.endsWith('/audit') ? 'audit' : path.value.endsWith('/migration') ? 'migration' : 'words')
const editingScript = computed(() => path.value.startsWith('/scripts/'))
const scriptId = computed(() => editingScript.value && path.value !== '/scripts/new' ? path.value.split('/')[2] : undefined)
const session = ref<Session | null>(null)
const checking = ref(true)
const signingOut = ref(false)
const error = ref('')

async function signedIn(value: Session) {
  session.value = value
  await nextTick()
  document.querySelector<HTMLElement>('#workspace-main')?.focus()
}

function signedOut() {
  session.value = null
  error.value = ''
  history.replaceState(null, '', '/')
  path.value = '/'
}

async function signOut() {
  if (!session.value) return
  signingOut.value = true
  error.value = ''
  try {
    await workspace.signOut(session.value.csrf_token)
    signedOut()
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    signingOut.value = false
  }
}

const runtimeError = ref(false)
async function connect() {
  checking.value = true
  runtimeError.value = false
  try {
    await loadRuntime()
  } catch {
    runtimeError.value = true
    checking.value = false
    return
  }
  try {
    session.value = await workspace.session()
  } catch {
    // Login handles unavailable demo services and expired sessions.
  } finally {
    checking.value = false
  }
}
onMounted(connect)
</script>

<template>
  <main v-if="checking" class="app-loading" role="status">正在连接工作台…</main>
  <main v-else-if="runtimeError" class="app-loading">
    <p role="alert">暂时无法连接工作台。</p>
    <button class="button secondary" @click="connect">重新连接</button>
  </main>
  <LoginPage v-else-if="!session" @sign-in="signedIn" />
  <WorkspaceShell v-else :section="mode" :session="session" :signing-out="signingOut" :error="error" @logout="signOut">
    <Connections v-if="mode === 'connections'" :session="session" @session-expired="signedOut" />
    <GrowthWorkspace v-else-if="mode === 'growth'" :session="session" @session-expired="signedOut" />
    <PublicationDetail v-else-if="publicationId" :plan-id="publicationId" :session="session" @session-expired="signedOut" />
    <BenchmarkWorkspace v-else-if="mode === 'benchmark'" :session="session" :view="path === '/topics' ? 'topics' : 'benchmark'" @session-expired="signedOut" />
    <SettingsWorkspace v-else-if="mode === 'settings'" :session="session" :view="settingsView" @session-expired="signedOut" />
    <OperationsDashboard v-else-if="mode === 'dashboard'" @session-expired="signedOut" />
    <MaterialsLibrary v-else-if="mode === 'materials'" :session="session" @session-expired="signedOut" />
    <ScheduleCalendar v-else-if="mode === 'schedule'" :session="session" @session-expired="signedOut" />
    <ScriptEditor v-else-if="editingScript" :script-id="scriptId" :session="session" @session-expired="signedOut" />
    <ScriptDirectory v-else-if="mode === 'scripts'" @session-expired="signedOut" />
    <ProfileDirectory v-else :session="session" @session-expired="signedOut" />
  </WorkspaceShell>
</template>
