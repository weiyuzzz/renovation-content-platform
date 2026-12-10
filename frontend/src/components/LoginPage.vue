<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { errorMessage, roleNames, workspace, type Account, type Session } from '../api/workspace'

const emit = defineEmits<{ signIn: [session: Session] }>()
const choices = ref<Account[]>([])
const selected = ref('')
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

async function signIn() {
  if (!selected.value || submitting.value) return
  submitting.value = true
  error.value = ''
  try {
    emit('signIn', await workspace.signIn(selected.value))
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    submitting.value = false
  }
}

onMounted(load)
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
        <p class="page-description">选择测试身份，查看对应的档案和操作权限。</p>
        <fieldset class="account-list" :disabled="submitting" v-if="choices.length">
          <legend class="sr-only">测试账号</legend>
          <label v-for="account in choices" :key="account.id" class="account-option">
            <input type="radio" name="demo-account" :value="account.id" v-model="selected">
            <span class="account-name">
              <strong>{{ roleNames[account.role] }}</strong>
              <span>{{ roleDetails[account.role] }}</span>
            </span>
            <span class="account-username">{{ account.username }}</span>
          </label>
        </fieldset>
        <p v-else-if="loading" role="status" class="inline-message">正在读取测试账号…</p>
        <p v-else-if="!error" class="inline-message">暂无可用测试账号。</p>
        <p v-if="error" role="alert" class="inline-message error">{{ error }}</p>
        <button v-if="choices.length" class="button primary sign-in-submit" type="submit" :disabled="submitting || !selected">
          {{ submitting ? '正在登录…' : '进入工作台' }}
        </button>
        <button v-else-if="!loading" class="button secondary" type="button" @click="load">重新读取账号</button>
        <p class="sign-in-note">测试环境 · 仅使用模拟数据</p>
      </form>
    </section>
  </main>
</template>
