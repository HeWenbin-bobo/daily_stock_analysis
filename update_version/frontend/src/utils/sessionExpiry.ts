export function redirectToLogin(pathname = window.location.pathname, search = window.location.search): void {
  if (pathname === '/login') return
  const target = `${pathname}${search}` || '/'
  window.location.href = `/login?redirect=${encodeURIComponent(target)}`
}

export function isBusinessUnauthorized(status: number | undefined, path: string | undefined): boolean {
  return status === 401 && path !== '/login' && !path?.startsWith('/api/v1/auth/')
}
