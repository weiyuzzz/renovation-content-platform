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
import ScheduleCalendar from './components/ScheduleCalendar.vue'
import { errorMessage, workspace, type Session } from './api/workspace'

const path = ref(location.pathname)
const publicationId = computed(() => path.value.startsWith('/schedule/') ? path.value.split('/')[2] : undefined)
const mode = computed(() => path.value === '/materials' ? 'materials' : path.value === '/dashboard' ? 'dashboard' : (path.value === '/schedule' || publicationId.value) ? 'schedule' : path.value.startsWith('/scripts') ? 'scripts' : 'ips')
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

onMounted(async () => {
  try {
    session.value = await workspace.session()
  } catch {
    // Login handles unavailable demo services and expired sessions.
  } finally {
    checking.value = false
  }
})
</script>

<template>
  <main v-if="checking" class="app-loading" role="status">正在连接工作台…</main>
  <LoginPage v-else-if="!session" @sign-in="signedIn" />
  <WorkspaceShell v-else :section="mode" :session="session" :signing-out="signingOut" :error="error" @logout="signOut">
    <PublicationDetail v-if="publicationId" :plan-id="publicationId" :session="session" @session-expired="signedOut" />
    <OperationsDashboard v-else-if="mode === 'dashboard'" @session-expired="signedOut" />
    <MaterialsLibrary v-else-if="mode === 'materials'" :session="session" @session-expired="signedOut" />
    <ScheduleCalendar v-else-if="mode === 'schedule'" :session="session" @session-expired="signedOut" />
    <ScriptEditor v-else-if="editingScript" :script-id="scriptId" :session="session" @session-expired="signedOut" />
    <ScriptDirectory v-else-if="mode === 'scripts'" :session="session" @session-expired="signedOut" />
    <ProfileDirectory v-else :session="session" @session-expired="signedOut" />
  </WorkspaceShell>
</template>
