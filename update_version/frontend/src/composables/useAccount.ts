import { onBeforeUnmount, onMounted, ref } from 'vue'
import { isBusinessUnauthorized, redirectToLogin } from '../utils/sessionExpiry'

export interface AccountInfo {
  id: string
  username: string
  role: 'superadmin' | 'user'
}

const currentUser = ref<AccountInfo | null>(null)
const menuOpen = ref(false)
const showLogout = ref(false)
const loggingOut = ref(false)
const errorMessage = ref('')

export function useAccount() {
  let cleanup: (() => void) | undefined
  async function refresh() {
    const response = await fetch('/api/v1/auth/status', { credentials: 'include' })
    if (!response.ok) throw new Error('无法获取当前账号状态')
    const data = await response.json()
    currentUser.value = data.loggedIn ? data.currentUser : null
    if (data.authEnabled && !data.loggedIn) redirectToLogin()
    return data
  }

  async function logout() {
    loggingOut.value = true
    errorMessage.value = ''
    try {
      const response = await fetch('/api/v1/auth/logout', { method: 'POST', credentials: 'include' })
      if (!response.ok && response.status !== 401) throw new Error('退出登录失败，请稍后重试')
      currentUser.value = null
      showLogout.value = false
      window.location.replace('/login')
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '退出登录失败'
    } finally {
      loggingOut.value = false
    }
  }

  function goToSettings() {
    menuOpen.value = false
    window.dispatchEvent(new CustomEvent('dsa-open-account-settings'))
  }

  onMounted(() => {
    const onExpired = () => {
      currentUser.value = null
      redirectToLogin()
    }
    const onUnauthorized = (event: Event) => {
      const request = event.target as XMLHttpRequest | null
      if (request && isBusinessUnauthorized(request.status, request.responseURL ? new URL(request.responseURL).pathname : undefined)) onExpired()
    }
    window.addEventListener('dsa-session-expired', onExpired)
    window.addEventListener('dsa-http-unauthorized', onUnauthorized)
    void refresh().catch(() => { currentUser.value = null })
    cleanup = () => {
      window.removeEventListener('dsa-session-expired', onExpired)
      window.removeEventListener('dsa-http-unauthorized', onUnauthorized)
    }
  })

  onBeforeUnmount(() => {
    menuOpen.value = false
    cleanup?.()
  })

  return {
    currentUser, menuOpen, showLogout, loggingOut, errorMessage,
    refresh, logout, goToSettings,
  }
}
