import { apiFetch } from './useApi'

const tabSessionKey = 'arcade-tab-game-id'
const tabReplyTimeout = 450
let activeGameId: string | null = null
let authChannel: BroadcastChannel | undefined

function openAuthChannel() {
  if (import.meta.server || typeof BroadcastChannel === 'undefined') return
  if (authChannel) return authChannel
  try {
    const channel = new BroadcastChannel('ai-arcade-open-tabs')
    channel.addEventListener('message', ({ data }) => {
      if (data?.type === 'find-sign-in' && typeof data.id === 'string' && activeGameId) {
        channel.postMessage({ type: 'open-sign-in', id: data.id, gameId: activeGameId })
      }
    })
    authChannel = channel
    return channel
  } catch {
    // Tab sharing is optional in browsers that block it.
  }
}

async function findOpenSignIn(): Promise<string | null> {
  const channel = openAuthChannel()
  if (!channel || !globalThis.crypto?.randomUUID) return null

  const id = crypto.randomUUID()
  return new Promise((resolve) => {
    function finish(gameId: string | null) {
      clearTimeout(timer)
      channel?.removeEventListener('message', receive)
      resolve(gameId)
    }

    function receive({ data }: MessageEvent) {
      if (data?.type === 'open-sign-in' && data.id === id && typeof data.gameId === 'string' && data.gameId) {
        finish(data.gameId)
      }
    }

    const timer = setTimeout(() => finish(null), tabReplyTimeout)
    channel.addEventListener('message', receive)
    try {
      channel.postMessage({ type: 'find-sign-in', id })
    } catch {
      finish(null)
    }
  })
}

export interface UserProfile {
  username: string
  game_id: string
  role: string
  email: string
  created_at: string
}

export function useAuth() {
  const user = useState<UserProfile | null>('arcade_user', () => null)
  const loaded = useState<boolean>('arcade_auth_loaded', () => false)

  function setSignedInUser(profile: UserProfile | null) {
    user.value = profile
    loaded.value = true
    if (import.meta.client) {
      activeGameId = profile?.game_id ?? null
      if (profile) openAuthChannel()
    }
    try {
      if (profile) sessionStorage.setItem(tabSessionKey, profile.game_id)
      else sessionStorage.removeItem(tabSessionKey)
    } catch {
      // If storage is unavailable, sign-in lasts until the next full page load.
    }
  }

  async function fetchMe(): Promise<UserProfile | null> {
    let signedInGameId: string | null = null
    try {
      signedInGameId = sessionStorage.getItem(tabSessionKey)
    } catch { /* Storage can be blocked by the browser. */ }
    signedInGameId ??= await findOpenSignIn()
    if (!signedInGameId) {
      setSignedInUser(null)
      return null
    }

    try {
      const data = await apiFetch<{ user: UserProfile }>('/api/me')
      const profile = data.user.game_id === signedInGameId ? data.user : null
      setSignedInUser(profile)
      return profile
    } catch {
      setSignedInUser(null)
      return null
    }
  }

  async function register(email: string, username: string, password: string, password_again: string) {
    const data = await apiFetch<{ user: UserProfile }>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, username, password, password_again }),
      skipRefresh: true,
    })
    setSignedInUser(data.user)
    return data.user
  }

  async function signIn(email: string, password: string) {
    const data = await apiFetch<{ user: UserProfile }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
      skipRefresh: true,
    })
    setSignedInUser(data.user)
    return data.user
  }

  async function signOut() {
    await apiFetch('/api/auth/logout', { method: 'POST', skipRefresh: true })
    setSignedInUser(null)
  }

  async function signOutEverywhere() {
    await apiFetch('/api/auth/logout-all', { method: 'POST' })
    setSignedInUser(null)
  }

  async function forgotPassword(email: string) {
    return apiFetch<{ message: string; reset_enabled: boolean }>('/api/auth/forgot', {
      method: 'POST',
      body: JSON.stringify({ email }),
      skipRefresh: true,
    })
  }

  async function resetPassword(code: string, new_password: string, password_again: string) {
    const result = await apiFetch<{ message: string }>('/api/auth/reset', {
      method: 'POST',
      body: JSON.stringify({ code, new_password, password_again }),
      skipRefresh: true,
    })
    setSignedInUser(null)
    return result
  }

  async function changeUsername(current_password: string, username: string) {
    const data = await apiFetch<{ user: UserProfile }>('/api/account/username', {
      method: 'PATCH',
      body: JSON.stringify({ current_password, username }),
    })
    user.value = data.user
    return data.user
  }

  async function changePassword(current_password: string, new_password: string, password_again: string) {
    await apiFetch('/api/account/password', {
      method: 'PATCH',
      body: JSON.stringify({ current_password, new_password, password_again }),
    })
    setSignedInUser(null)
  }

  async function deleteAccount(current_password: string) {
    await apiFetch('/api/account/delete', {
      method: 'POST',
      body: JSON.stringify({ current_password }),
    })
    setSignedInUser(null)
  }

  return {
    user,
    loaded,
    fetchMe,
    register,
    signIn,
    signOut,
    signOutEverywhere,
    forgotPassword,
    resetPassword,
    changeUsername,
    changePassword,
    deleteAccount,
  }
}
