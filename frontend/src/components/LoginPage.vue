<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { isMock, environmentName, errorMessage, roleNames, workspace, type Account, type Session } from '../api/workspace'

const emit = defineEmits<{ signIn: [session: Session] }>()
const choices = ref<Account[]>([])
const username = ref('')
const password = ref('')
const selected = ref('')
const showMore = ref(false)
const extraSelection = ref('')
const loading = ref(true)
const submitting = ref(false)
const error = ref('')
const roleDetails = { operator: '查看、创建与维护 IP 档案', owner: '查看全部 IP 档案', author: '查看分配给自己的 IP' }

async function load() {
  loading.value = true
  error.value = ''
  try {
    choices.value = (await workspace.accounts()).items
    selected.value = choices.value[0]?.id ?? ''
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    loading.value = false
  }
}

async function toggleAccounts() {
  if (showMore.value) {
    showMore.value = false
    extraSelection.value = ''
    return
  }
  try {
    const defaults = new Set(choices.value.map(account => account.id))
    extraAccounts.value = (await workspace.accounts(true)).items.filter(account => !defaults.has(account.id))
    showMore.value = true
  } catch (failure) { error.value = errorMessage(failure) }
}

const extraAccounts = ref<Account[]>([])

async function signIn() {
  if (submitting.value || (isMock ? !selected.value : !username.value || !password.value)) return
  submitting.value = true
  error.value = ''
  try {
    emit('signIn', isMock ? await workspace.signIn(extraSelection.value || selected.value)
      : await workspace.login(username.value, password.value))
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    password.value = ''
    submitting.value = false
  }
}

onMounted(() => { if (isMock) void load() })
</script>

<template>
  <main class="sign-in">
    <section class="sign-in-identity" aria-label="平台简介">
      <div class="sign-in-intro">
        <p class="sign-in-title">筑作</p>
        <p class="sign-in-purpose">家装内容运营工作台</p>
      </div>
    </section>

    <section class="sign-in-content">
      <form class="sign-in-form" @submit.prevent="signIn">
        <h1>登录工作台</h1>
        <div v-if="!isMock" class="operations-form login-fields">
          <label>账号名<input v-model.trim="username" autocomplete="username" required maxlength="80" :disabled="submitting"></label>
          <label>密码<input v-model="password" type="password" autocomplete="current-password" required maxlength="128" :disabled="submitting"></label>
        </div>
        <template v-else>
        <p class="page-description">选择测试身份，查看对应的档案和操作权限。</p>
        <fieldset class="account-list" :disabled="submitting" v-if="choices.length">
          <legend class="sr-only">测试账号</legend>
          <label v-for="account in choices" :key="account.id" class="account-option">
            <input type="radio" name="demo-account" :value="account.id" v-model="selected" @change="extraSelection = ''">
            <span class="account-name">
              <strong>{{ roleNames[account.role] }}</strong>
              <span>{{ roleDetails[account.role] }}</span>
            </span>
            <span class="account-username">{{ account.username }}</span>
          </label>
        </fieldset>
        <p v-else-if="loading" role="status" class="inline-message">正在读取测试账号…</p>
        <p v-else-if="!error" class="inline-message">暂无可用测试账号。</p>
        <div v-if="choices.length" class="demo-more-accounts">
          <button type="button" class="button secondary" :disabled="submitting" :aria-expanded="showMore" @click="toggleAccounts">
            {{ showMore ? '收起测试账号' : '更多测试账号' }}
          </button>
          <label v-if="showMore && extraAccounts.length">选择其他账号
            <select v-model="extraSelection" :disabled="submitting">
              <option value="">使用上方已选账号</option>
              <option v-for="account in extraAccounts" :key="account.id" :value="account.id">
                {{ account.display_name }} · {{ account.username }} · {{ roleNames[account.role] }}
              </option>
            </select>
          </label>
          <p v-else-if="showMore">没有其他可登录的测试账号。</p>
        </div>
        </template>
        <p v-if="error" role="alert" class="inline-message error">{{ error }}</p>
        <button v-if="!isMock || choices.length" class="button primary sign-in-submit" type="submit" :disabled="submitting || (isMock && !selected)">
          {{ submitting ? '正在登录…' : '进入工作台' }}
        </button>
        <button v-else-if="!loading" class="button secondary" type="button" @click="load">重新读取账号</button>
        <p class="sign-in-note">{{ environmentName }} · {{ isMock ? '仅使用模拟数据' : '使用独立账号登录' }}</p>
      </form>
    </section>
  </main>
</template>
