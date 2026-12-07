import { appendResponseHeader, defineEventHandler, getHeader, readRawBody, sendStream, setResponseHeader, setResponseStatus } from 'h3'

const ALLOWED_ROUTES: Array<[string, RegExp]> = [
  ['GET', /^health$/],
  ['GET', /^setup\/status$/],
  ['POST', /^setup\/(test-key|save)$/],
  ['POST', /^auth\/(register|login|refresh|logout|logout-all|forgot|reset)$/],
  ['GET', /^me$/],
  ['GET', /^account\/(model-provider|budget)$/],
  ['PATCH', /^account\/(username|password|model-provider)$/],
  ['POST', /^account\/delete$/],
  ['GET', /^leaderboard\/(mystery|kitchen|quiz)$/],
  ['POST', /^games\/mystery\/games$/],
  ['GET', /^games\/mystery\/games\/[A-Za-z0-9_-]+$/],
  ['POST', /^games\/mystery\/games\/[A-Za-z0-9_-]+\/(ask|search|files|accuse|confirm)$/],
  ['POST', /^games\/kitchen\/orders$/],
  ['POST', /^games\/kitchen\/ingredients\/check$/],
  ['GET', /^games\/kitchen\/orders\/[A-Za-z0-9_-]+$/],
  ['POST', /^games\/kitchen\/orders\/[A-Za-z0-9_-]+\/cook$/],
  ['POST', /^games\/quiz\/games$/],
  ['GET', /^games\/quiz\/games\/[A-Za-z0-9_-]+$/],
  ['POST', /^games\/quiz\/games\/[A-Za-z0-9_-]+\/(answer|next)$/],
]

function isAllowed(method: string, path: string): boolean {
  if (!path || path.includes('..') || path.includes('//') || path.includes('?') || path.includes('#')) {
    return false
  }
  const upper = method.toUpperCase()
  return ALLOWED_ROUTES.some(([m, pattern]) => m === upper && pattern.test(path))
}

export default defineEventHandler(async (event) => {
  const rawParam = event.context.params?.path || ''
  const path = Array.isArray(rawParam) ? rawParam.join('/') : String(rawParam).replace(/^\/+|\/+$/g, '')
  const method = (event.method || 'GET').toUpperCase()

  if (!isAllowed(method, path)) {
    setResponseStatus(event, 404)
    return { error: { code: 'not_found', message: 'Endpoint not found.' } }
  }

  const config = useRuntimeConfig(event)
  const gatewayBase = String(config.gatewayUrl || 'http://127.0.0.1:8300').replace(/\/+$/, '')
  const targetUrl = `${gatewayBase}/api/${path}`

  const headers: Record<string, string> = {}
  const cookie = getHeader(event, 'cookie')
  if (cookie) headers.cookie = cookie
  const accept = getHeader(event, 'accept')
  if (accept) headers.accept = accept
  const contentType = getHeader(event, 'content-type')
  if (contentType) headers['content-type'] = contentType
  const requestId = getHeader(event, 'x-request-id')
  if (requestId) headers['x-request-id'] = requestId

  let body: BodyInit | undefined
  if (method !== 'GET' && method !== 'HEAD') {
    const rawBody = await readRawBody(event, false)
    if (rawBody && rawBody.length > 0) {
      body = new Uint8Array(rawBody)
    }
  }

  let upstream: Response
  try {
    upstream = await fetch(targetUrl, {
      method,
      headers,
      body,
    })
  } catch {
    setResponseStatus(event, 503)
    return { error: { code: 'gateway_unavailable', message: 'The arcade gateway is currently unavailable.' } }
  }

  setResponseStatus(event, upstream.status)

  const setCookies = typeof upstream.headers.getSetCookie === 'function' ? upstream.headers.getSetCookie() : []
  for (const c of setCookies) {
    appendResponseHeader(event, 'set-cookie', c)
  }

  for (const hdr of ['content-type', 'retry-after', 'cache-control', 'x-request-id']) {
    const val = upstream.headers.get(hdr)
    if (val) {
      setResponseHeader(event, hdr, val)
    }
  }

  const respType = upstream.headers.get('content-type') || ''
  if (respType.toLowerCase().includes('text/event-stream') && upstream.body) {
    return sendStream(event, upstream.body)
  }

  return new Uint8Array(await upstream.arrayBuffer())
})
