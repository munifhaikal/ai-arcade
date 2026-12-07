const PUBLIC_ROUTES = new Set(['/login', '/forgot-password', '/reset-password', '/setup'])

export default defineNuxtRouteMiddleware(async (to) => {
  if (import.meta.server) {
    return
  }

  // First-run Player mode guard: send unconfigured players to /setup
  try {
    const setupStatus = await $fetch<{ player_mode: boolean; configured: boolean }>('/api/setup/status')
    if (setupStatus.player_mode && !setupStatus.configured && to.path !== '/setup') {
      return navigateTo('/setup')
    }
  } catch {
    // Allow auth checks to proceed normally if status probe fails
  }

  const { user, loaded, fetchMe } = useAuth()
  if (!loaded.value) {
    await fetchMe()
  }

  const isPublic = PUBLIC_ROUTES.has(to.path)
  if (!user.value && !isPublic) {
    if (to.path === '/games/quiz') {
      const id = to.query.id
      return navigateTo({ path: '/login', query: { resumeQuiz: quizResumeRoute(id) ? id : '' } })
    }
    return navigateTo('/login')
  }
  if (user.value && to.path === '/login') {
    return navigateTo(quizResumeRoute(to.query.resumeQuiz) ?? '/')
  }
})
