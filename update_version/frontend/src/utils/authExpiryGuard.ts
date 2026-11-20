export function installAuthExpiryGuard(): void {
  const redirectIfUnauthorized = (status: number, responseUrl: string): void => {
    const path = new URL(responseUrl, window.location.origin).pathname
    if (status !== 401 || path.startsWith('/api/v1/auth/') || window.location.pathname === '/login') return
    window.location.href = `/login?redirect=${encodeURIComponent(window.location.pathname + window.location.search)}`
  }

  const originalFetch = window.fetch.bind(window)
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const response = await originalFetch(input, init)
    const url = input instanceof Request ? input.url : String(input)
    redirectIfUnauthorized(response.status, url)
    return response
  }

  const originalOpen = XMLHttpRequest.prototype.open
  const originalSend = XMLHttpRequest.prototype.send
  const open = function(this: XMLHttpRequest, method: string, url: string | URL, async?: boolean, username?: string | null, password?: string | null): void {
    this.addEventListener('readystatechange', () => {
      if (this.readyState === XMLHttpRequest.DONE) redirectIfUnauthorized(this.status, this.responseURL || String(url))
    })
    originalOpen.call(this, method, url, async ?? true, username, password)
  }
  XMLHttpRequest.prototype.open = open as typeof XMLHttpRequest.prototype.open
  XMLHttpRequest.prototype.send = function(body?: Document | XMLHttpRequestBodyInit | null): void {
    originalSend.call(this, body)
  }
}
