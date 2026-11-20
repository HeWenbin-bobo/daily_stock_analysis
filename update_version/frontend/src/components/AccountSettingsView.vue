<script setup lang="ts">
import { ref } from 'vue'
import { NAlert, NButton, NCard, NForm, NFormItem, NInput } from 'naive-ui'
import { useAccount } from '../composables/useAccount'

const { currentUser } = useAccount()
const currentPassword = ref('')
const newPassword = ref('')
const passwordConfirm = ref('')
const saving = ref(false)
const error = ref('')
const success = ref('')

async function changePassword() {
  error.value = ''
  success.value = ''
  if (newPassword.value !== passwordConfirm.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  saving.value = true
  try {
    const response = await fetch('/api/v1/auth/change-password', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        currentPassword: currentPassword.value,
        newPassword: newPassword.value,
        newPasswordConfirm: passwordConfirm.value,
      }),
    })
    if (!response.ok) {
      const data = await response.json()
      throw new Error(data.message || data.detail || '修改密码失败')
    }
    success.value = '密码已更新，请重新登录。'
    currentPassword.value = ''
    newPassword.value = ''
    passwordConfirm.value = ''
  } catch (reason: unknown) {
    error.value = reason instanceof Error ? reason.message : '修改密码失败，请稍后重试'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <n-card title="👤 个人账号" size="small" class="account-settings">
    <p>当前账号：{{ currentUser?.username }}</p>
    <p>角色：{{ currentUser?.role === 'superadmin' ? '超级管理员' : '普通用户' }}</p>
    <p v-if="currentUser?.role !== 'superadmin'">全局模型与用户配置由超级管理员维护，请联系管理员。</p>
    <n-alert v-if="error" type="error" closable @close="error = ''">{{ error }}</n-alert>
    <n-alert v-if="success" type="success">{{ success }}</n-alert>
    <n-form label-placement="top" @submit.prevent="changePassword">
      <n-form-item label="当前密码">
        <n-input v-model:value="currentPassword" type="password" show-password-on="click" autocomplete="current-password" />
      </n-form-item>
      <n-form-item label="新密码">
        <n-input v-model:value="newPassword" type="password" show-password-on="click" autocomplete="new-password" />
      </n-form-item>
      <n-form-item label="确认新密码">
        <n-input v-model:value="passwordConfirm" type="password" show-password-on="click" autocomplete="new-password" />
      </n-form-item>
      <n-button type="primary" attr-type="submit" :loading="saving" :disabled="!currentPassword || !newPassword || !passwordConfirm">修改密码</n-button>
    </n-form>
  </n-card>
</template>

<style scoped>
.account-settings { max-width: 520px; }
.n-alert { margin: 12px 0; }
</style>
