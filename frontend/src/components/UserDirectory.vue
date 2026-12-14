<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { managedRoleNames, userDirectory, type AccessState, type ManagedUser, type UserDirectory } from '../api/users'
import { growthEnabled, isMock, ApiError, errorMessage, type Session } from '../api/workspace'

const props = defineProps<{ session: Session }>()
const emit = defineEmits<{ sessionExpired: [] }>()
const data = ref<UserDirectory>()
const query = ref('')
const status = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const password = ref('')
const accountLabel = isMock ? '测试账号' : '账号'
const editing = ref(false)
const selected = ref<ManagedUser>()
const form = ref<AccessState & { display_name: string; username: string }>(emptyForm())
const editorHeading = ref<HTMLElement>()
const newButton = ref<HTMLButtonElement>()
const openButtonId = ref('')
const stale = ref(false)
const isOperator = computed(() => Boolean(props.session.user.roles.operator))
const rows = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return data.value?.items.filter(row =>
    (!status.value || row.enabled === (status.value === 'enabled')) &&
    (!needle || [row.display_name, row.username].some(text => text.toLowerCase().includes(needle))),
  ) ?? []
})

function emptyForm() {
  return { display_name: '', username: '', enabled: true, roles: [], ip_ids: [] }
}

function handleFailure(failure: unknown) {
  if (failure instanceof ApiError && failure.status === 401) emit('sessionExpired')
  else {
    const code = (failure instanceof ApiError ? failure.payload : null) as { error?: { code?: string } } | null
    stale.value = code?.error?.code === 'STALE_USER'
    error.value = errorMessage(failure)
  }
}

async function load() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { data.value = await userDirectory.list() }
  catch (failure) { handleFailure(failure) }
  finally { busy.value = false }
}

async function edit(row?: ManagedUser) {
  password.value = ''
  selected.value = row
  form.value = row
    ? { display_name: row.display_name, username: row.username, enabled: row.enabled, roles: [...row.roles], ip_ids: [...row.ip_ids] }
    : emptyForm()
  openButtonId.value = row ? 'edit-user-' + row.id : ''
  editing.value = true
  error.value = ''
  notice.value = ''
  stale.value = false
  await nextTick()
  editorHeading.value?.focus()
}

async function closeEditor() {
  password.value = ''
  editing.value = false
  error.value = ''
  stale.value = false
  await nextTick()
  const target = document.getElementById(openButtonId.value) ?? newButton.value
  target?.focus()
}

async function reloadEditor() {
  const id = selected.value?.id
  await load()
  if (!error.value && id) {
    const row = data.value?.items.find(user => user.id === id)
    if (row) await edit(row)
  }
}

async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const { username, ...values } = form.value
    const payload = password.value ? { ...values, password: password.value } : values
    const target = await userDirectory.save(payload, props.session.csrf_token, username, selected.value)
    if (target.session_revoked && target.id === props.session.user.id) {
      emit('sessionExpired')
      return
    }
    if (data.value) {
      const items = data.value.items.filter(row => row.id !== target.id)
      items.push(target)
      data.value.items = items.sort((left, right) => left.username.localeCompare(right.username))
    }
    await closeEditor()
    notice.value = target.session_revoked ? '授权已保存。该账号需要重新登录。' : accountLabel + '已保存。'
  } catch (failure) {
    handleFailure(failure)
    await nextTick()
    editorHeading.value?.focus()
  } finally { busy.value = false }
}

onMounted(() => { if (isOperator.value) void load() })
</script>

<template>
  <p v-if="!isOperator">当前角色没有用户与授权管理权限。</p>
  <template v-else>
    <p v-if="busy && !data" role="status">正在读取账号…</p>
    <p v-if="error && !editing" class="inline-message error" role="alert">{{ error }}</p>
    <p v-if="notice" class="inline-message success" role="status">{{ notice }}</p>
    <button v-if="!data && error" type="button" class="button secondary" @click="load">重新加载账号</button>
    <template v-if="data">
      <form v-if="editing" class="operations-form operations-detail account-editor" aria-labelledby="account-edit-title" @submit.prevent="save">
        <h2 id="account-edit-title" ref="editorHeading" tabindex="-1">{{ selected ? '编辑 ' + selected.display_name : '新建' + accountLabel }}</h2>
        <p v-if="error" class="inline-message error" role="alert">{{ error }}</p>
        <div class="operations-filters">
          <label v-if="!selected">账号名<input v-model="form.username" required minlength="3" maxlength="80"
            pattern="[a-z][a-z0-9_.\-]{2,79}" placeholder="例如 editor01" autocomplete="off" spellcheck="false"></label>
          <label v-else>账号名<input :value="selected.username" readonly></label>
          <label v-if="!isMock">{{ selected ? '重设密码（留空则不变）' : '初始密码' }}
            <input v-model="password" :required="!selected" minlength="12" maxlength="128" type="password"
                   autocomplete="new-password" placeholder="至少 12 个字符">
          </label>
          <label>显示名称<input v-model="form.display_name" required maxlength="100"></label>
          <label>账号状态<select v-model="form.enabled"><option :value="true">启用</option><option :value="false">停用</option></select></label>
        </div>
        <fieldset class="account-options">
          <legend>账号角色</legend>
          <p>操盘手可管理全部 IP，老板拥有全量只读权限，编导受下方 IP 授权限制。{{ growthEnabled ? '投放、客资按授权 IP 演练，客资人员仅见本人负责的记录。' : '投放、客资角色在 P0 仅登记。' }}</p>
          <div>
            <label v-for="role in data.roles" :key="role.code"><input v-model="form.roles" type="checkbox" :value="role.code">{{ role.name }}</label>
          </div>
        </fieldset>
        <fieldset class="account-options">
          <legend>授权 IP</legend>
          <p>选择可访问的 IP。更改账号状态、角色或 IP 会结束该账号的当前会话。</p>
          <div>
            <label v-for="ip in data.ips" :key="ip.id"><input v-model="form.ip_ids" type="checkbox" :value="ip.id">{{ ip.canonical_name }}</label>
          </div>
        </fieldset>
        <div class="operations-actions">
          <button type="submit" class="button primary" :disabled="busy || stale">{{ busy ? '正在保存…' : '保存账号' }}</button>
          <button v-if="stale" type="button" class="button secondary" :disabled="busy" @click="reloadEditor">载入最新账号</button>
          <button type="button" class="button secondary" :disabled="busy" @click="closeEditor">取消</button>
        </div>
      </form>
      <template v-else>
        <div class="operations-filters">
          <label>账号名或显示名称<input v-model="query" type="search" maxlength="100"></label>
          <label>筛选账号状态<select v-model="status"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select></label>
          <button ref="newButton" type="button" class="button primary" @click="edit()">新建{{ accountLabel }}</button>
        </div>
        <section aria-label="账号列表" class="operations-results">
          <p v-if="!rows.length">没有符合条件的账号。</p>
          <article v-for="row in rows" :key="row.id" class="operations-row access-row">
            <div><h2>{{ row.display_name }}</h2><p>{{ row.username }}</p></div>
            <div><strong>{{ row.enabled ? '启用' : '停用' }}</strong><p>{{ row.roles.map(role => managedRoleNames[role]).join('、') || '未分配角色' }} · {{ row.ip_ids.length }} 个授权 IP</p></div>
            <button :id="'edit-user-' + row.id" type="button" class="button secondary"
              :aria-label="'编辑 ' + row.display_name" @click="edit(row)">编辑授权</button>
          </article>
        </section>
      </template>
    </template>
  </template>
</template>
