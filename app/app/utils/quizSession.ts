export function quizResumeRoute(value: unknown) {
  if (value === '') return { path: '/games/quiz' }
  if (typeof value === 'string' && /^quz_[a-f0-9]{12}$/.test(value)) {
    return { path: '/games/quiz', query: { id: value } }
  }
  return undefined
}
