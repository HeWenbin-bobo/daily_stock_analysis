<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { NButton, NModal, NTag } from 'naive-ui'
import { useAccount } from '../composables/useAccount'

const { currentUser, menuOpen, showLogout, loggingOut, errorMessage, logout, goToSettings } = useAccount()
const roleLabel = computed(() => currentUser.value?.role === 'superadmin' ? '超级管理员' : '普通用户')
const initial = computed(() => currentUser.value?.username.slice(0, 1).toUpperCase() || 'U')
const root = ref<HTMLElement | null>(null)

function onDocumentClick(event: MouseEvent) {
  if (!root.value?.contains(event.target as Node)) menuOpen.value = false
}
function onDocumentKey(event: KeyboardEvent) {
  if (event.key === 'Escape') menuOpen.value = false
}
onMounted(() => {
  document.addEventListener('click', onDocumentClick)
  document.addEventListener('keydown', onDocumentKey)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocumentClick)
  document.removeEventListener('keydown', onDocumentKey)
})
</script>

<template>
  <div v-if="currentUser" ref="root" class="account-menu">
    <button
      type="button"
      class="account-trigger"
      :aria-label="`当前账号：${currentUser.username}，${roleLabel}`"
      :aria-expanded="menuOpen"
      aria-haspopup="menu"
      @click="menuOpen = !menuOpen"
    >
      <span class="account-avatar">{{ initial }}</span>
      <span class="account-summary">
        <strong>{{ currentUser.username }}</strong>
        <small>{{ roleLabel }}</small>
      </span>
      <span class="account-chevron" :class="{ open: menuOpen }">⌄</span>
    </button>
    <div v-if="menuOpen" class="account-dropdown" role="menu">
      <div class="account-details">
        <strong>{{ currentUser.username }}</strong>
        <n-tag size="small" :type="currentUser.role === 'superadmin' ? 'success' : 'default'">{{ roleLabel }}</n-tag>
      </div>
      <button type="button" role="menuitem" @click="goToSettings">个人设置</button>
      <button type="button" role="menuitem" class="logout-item" @click="menuOpen = false; showLogout = true">退出登录</button>
    </div>
    <n-modal v-model:show="showLogout" preset="dialog" title="退出登录" positive-text="确认退出" negative-text="取消" :loading="loggingOut" @positive-click="logout">
      <p>确认退出 {{ currentUser.username }} 吗？退出后需要重新输入账号、密码和验证码。</p>
      <p v-if="errorMessage" class="logout-error">{{ errorMessage }}</p>
    </n-modal>
  </div>
</template>

<style scoped>
.account-menu { position: relative; }
.account-trigger { display: flex; align-items: center; gap: 9px; padding: 7px 10px; border: 1px solid var(--color-border); border-radius: 12px; background: var(--color-elevated); color: var(--text-primary); cursor: pointer; }
.account-trigger:hover { border-color: var(--color-primary, #3b82f6); }
.account-avatar { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: linear-gradient(135deg, #2563eb, #0ea5e9); color: white; font-weight: 700; }
.account-summary { display: flex; flex-direction: column; align-items: flex-start; line-height: 1.25; }
.account-summary strong { font-size: 13px; }
.account-summary small { margin-top: 3px; color: var(--text-secondary); font-size: 11px; }
.account-chevron { color: var(--text-secondary); transition: transform .15s; }
.account-chevron.open { transform: rotate(180deg); }
.account-dropdown { position: absolute; right: 0; top: calc(100% + 8px); z-index: 100; width: 210px; padding: 6px; border: 1px solid var(--color-border); border-radius: 12px; background: var(--color-card); box-shadow: 0 12px 35px rgba(15, 23, 42, .18); }
.account-details { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 9px 10px 12px; margin-bottom: 4px; border-bottom: 1px solid var(--color-border); }
.account-dropdown button { display: block; width: 100%; padding: 9px 10px; border: 0; border-radius: 7px; background: transparent; color: var(--text-primary); text-align: left; cursor: pointer; }
.account-dropdown button:hover { background: var(--color-elevated); }
.account-dropdown .logout-item { color: #dc2626; }
.logout-error { color: #dc2626; }
@media (max-width: 640px) { .account-summary { display: none; } .account-trigger { padding: 5px; } }
</style>
