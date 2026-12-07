export interface ApiErrorPayload {
  error?: {
    code?: string
    message?: string
  }
  detail?: string
}

export class ArcadeApiError extends Error {
  status: number
  code: string
  retryAfter?: number

  constructor(message: string, status: number, code = 'api_error', retryAfter?: number) {
    super(message)
    this.status = status
    this.code = code
    this.retryAfter = retryAfter
  }
}

function rateLimitReason(path: string, method: string) {
  if (path === '/api/auth/login') return 'Too many sign-in attempts.'
  if (path === '/api/auth/register') return 'Too many accounts were requested in a short time.'
  if (path === '/api/auth/forgot') return 'Too many password reset requests.'
  if (/^\/api\/games\/[^/]+\/(games|orders)$/.test(path) && method === 'POST') {
    return 'You’ve reached the limit for starting games across the arcade.'
  }
  if (path.startsWith('/api/leaderboard/')) return 'The Champion Board was refreshed too often.'
  if (path.startsWith('/api/games/')) {
    return method === 'GET' ? 'The game was refreshed too often.' : 'Too many game actions in a short time.'
  }
  return 'Too many requests in a short time.'
}

export function formatApiError(
  status: number,
  data: ApiErrorPayload | null,
  retryHeader: string | null,
  path = '',
  method = 'GET',
): ArcadeApiError {
  const detail = data?.error?.message ?? data?.detail
  const message = typeof detail === 'string' ? detail.trim() : ''
  const code = data?.error?.code || 'api_error'
  const endpoint = path.split('?')[0] ?? ''
  if (code === 'daily_budget_reached' || code === 'budget_unavailable') {
    // The server message already says when the daily budget resets (for example "in about 7 h 12 min").
    const secs = Math.max(1, Number.parseInt(retryHeader || '60', 10) || 60)
    const fallback = code === 'daily_budget_reached'
      ? 'You’ve used today’s AI budget. Your games are saved; try again after the daily reset (midnight UTC).'
      : 'The arcade can’t check your AI budget right now. Try again shortly.'
    return new ArcadeApiError(message || fallback, status, code, secs)
  }
  if (status === 429) {
    const secs = Math.max(1, Number.parseInt(retryHeader || '5', 10) || 5)
    const reason = /daily.*budget/i.test(message)
      ? 'You’ve reached today’s limit for AI actions.'
      : rateLimitReason(endpoint, method.toUpperCase())
    return new ArcadeApiError(`${reason} Try again in ${secs} seconds.`, 429, 'rate_limited', secs)
  }
  if (code === 'model_timeout') {
    return new ArcadeApiError('The AI took too long to reply. Try again.', status, code)
  }
  if (code === 'model_error') {
    return new ArcadeApiError('The AI couldn’t reply. Try again in a moment.', status, code)
  }
  if (code === 'question_generation_failed') {
    return new ArcadeApiError('The quiz couldn’t find a fresh question for this topic. Try again.', status, code)
  }
  if (status >= 500) {
    const reason = status === 504
      ? 'The arcade took too long to reply. Try again in a moment.'
      : 'The arcade service couldn’t complete the request. Try again in a moment.'
    return new ArcadeApiError(reason, status, code)
  }
  if (status === 401 && (code === 'unauthorized' || !message) && endpoint !== '/api/auth/login') {
    return new ArcadeApiError('Your session has ended. Sign in again to continue.', status, code)
  }
  return new ArcadeApiError(message || 'The arcade couldn’t complete the request. Try again.', status, code)
}

export function playerError(error: unknown, action: string): string {
  if (error instanceof ArcadeApiError) return `Could not ${action}. ${error.message}`
  if (error instanceof TypeError) return `Could not ${action}. Check your connection to the arcade and try again.`
  return `Could not ${action}. Something went wrong. Try again.`
}

let pendingRefresh: Promise<boolean> | undefined

async function renewSession(): Promise<boolean> {
  const refresh = async () => {
    // Another tab may have rotated the cookies while this request was waiting.
    const current = await fetch('/api/me', { credentials: 'include', cache: 'no-store' })
    if (current.ok) return true
    if (current.status !== 401) {
      throw formatApiError(current.status, null, current.headers.get('retry-after'), '/api/me')
    }

    const response = await fetch('/api/auth/refresh', { method: 'POST', credentials: 'include' })
    if (!response.ok && response.status !== 401) {
      throw formatApiError(response.status, null, response.headers.get('retry-after'), '/api/auth/refresh', 'POST')
    }
    return response.ok
  }

  if (typeof window === 'undefined') return refresh()
  if (!pendingRefresh) {
    const locks = navigator.locks
    const coordinatedRefresh = async () => locks ? await locks.request('ai-arcade-refresh-session', refresh) : refresh()
    pendingRefresh = coordinatedRefresh().finally(() => {
      pendingRefresh = undefined
    })
  }
  return pendingRefresh
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit & { skipRefresh?: boolean } = {},
): Promise<T> {
  const { skipRefresh, ...fetchOpts } = options
  const headers = new Headers(fetchOpts.headers || {})
  if (fetchOpts.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const doFetch = () =>
    fetch(path, {
      ...fetchOpts,
      headers,
      credentials: 'include',
    })

  let response = await doFetch()
  if (response.status === 401 && !skipRefresh && !path.startsWith('/api/auth/')) {
    if (await renewSession()) {
      response = await doFetch()
    }
  }

  const text = await response.text()
  let parsed: any = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      if (response.ok) {
        throw new ArcadeApiError('The arcade sent an unreadable reply. Try again in a moment.', 502)
      }
      parsed = null
    }
  }

  if (!response.ok) {
    throw formatApiError(response.status, parsed, response.headers.get('retry-after'), path, fetchOpts.method)
  }
  return parsed as T
}
