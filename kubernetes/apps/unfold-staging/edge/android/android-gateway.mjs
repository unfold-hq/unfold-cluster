import { isIP } from 'node:net'
import { createServer } from 'node:http'

const prefix = '/android/v1'
const project = /^cp-[0-9a-f]{12}$/
const collect = /^\/api\/auth\/editor\/[a-zA-Z0-9_-]{12}$/
const detail = /^\/api\/client-projects\/cp-[0-9a-f]{12}$/
const changes = new Set(['/api/logout', '/api/desktop-chats'])

function permitted(path, body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return false
  const only = (...keys) => Object.keys(body).every(key => keys.includes(key))
  if (path === '/api/auth/editor') return only('client') && body.client === 'android'
  if (collect.test(path)) return only('secret') && typeof body.secret === 'string' && /^[\w-]{43}$/.test(body.secret)
  if (path === '/api/logout') return only()
  if (body.version !== 1 || body.op !== 'portable' || body.protocol !== 1) return false
  const common = ['version', 'op', 'protocol', 'action']
  if (body.action === 'directory') return only(...common)
  if (typeof body.id !== 'string' || !project.test(body.id)) return false
  if (body.action === 'sessions') return only(...common, 'id')
  const target = [...common, 'id', 'chat', 'holder', 'access']
  if (body.action === 'history') return only(...target)
  return body.action === 'steer' && only(...target, 'epoch', 'operation', 'text')
}

const staging = 'http://unfold.unfold-staging.svc.cluster.local:4080'

function admission() {
  const entries = new Map()
  return (source, login) => {
    const now = Date.now()
    const ip = isIP(source) ? source : 'unknown'
    if (entries.size >= 4096) {
      for (const [key, state] of entries) if (now >= state.until) entries.delete(key)
      if (!entries.has(ip) && entries.size >= 4096) return false
    }
    const current = entries.get(ip)
    const bucket = current && now < current.until ? current : { until: now + 60000, starts: 0, requests: 0 }
    entries.set(ip, bucket)
    return ++bucket.requests <= 120 && (!login || ++bucket.starts <= 6)
  }
}

async function relay(req, res, upstream, admit) {
  const end = (status, data = {}) => {
    res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' })
    res.end(JSON.stringify(data))
  }
  const { headers, method, url } = req
  if (!url.startsWith(prefix + '/api/')) return end(404)
  const path = url.slice(prefix.length)
  const source = upstream === staging ? headers['cf-connecting-ip'] : req.socket.remoteAddress
  if (!admit(source, path === '/api/auth/editor')) return end(429)
  const login = path === '/api/auth/editor' || collect.test(path)
  const read = path === '/api/client-projects' || detail.test(path)
  if (!(read || login || changes.has(path))) return end(404)
  if (method !== (read ? 'GET' : 'POST')) return end(405)
  if (headers.cookie !== undefined || headers.origin !== undefined || headers['sec-fetch-site'] !== undefined) return end(403)
  const forward = {}
  if (login) {
    if (headers.authorization !== undefined) return end(403)
  } else {
    if (!/^Bearer vle_[\w-]{43}$/.test(headers.authorization ?? '')) return end(401)
    forward.authorization = headers.authorization
    if (!read) {
      if (headers['x-unfold-request'] !== '1') return end(403)
      forward['x-unfold-request'] = '1'
    }
  }
  let body
  if (!read) {
    if (headers['content-type']?.split(';')[0].trim() !== 'application/json') return end(415)
    const chunks = []
    let size = 0
    for await (const chunk of req) {
      size += chunk.length
      if (size > 98304) return end(413)
      chunks.push(chunk)
    }
    let input
    try { input = JSON.parse(Buffer.concat(chunks).toString('utf8')) } catch { return end(400) }
    if (!permitted(path, input)) return end(403)
    body = JSON.stringify(input)
    forward['content-type'] = 'application/json'
  }
  const reply = await fetch(upstream + path, { method, headers: forward, body, redirect: 'error', signal: AbortSignal.timeout(12000) })
  if (reply.headers.get('content-type')?.split(';')[0] !== 'application/json') {
    await reply.body?.cancel()
    return end(502)
  }
  end(reply.status, await reply.json())
}

export function androidGateway(upstream) {
  const origin = new URL(upstream)
  const admit = admission()
  if (upstream !== staging && (origin.origin !== upstream || origin.protocol !== 'http:' || origin.hostname !== '127.0.0.1')) {
    throw new Error('Expected the loopback origin of the Unfold server')
  }
  return createServer({ requestTimeout: 15000, headersTimeout: 10000 }, (req, res) => {
    relay(req, res, upstream, admit).catch(() => {
      if (!res.headersSent) res.writeHead(502, { 'cache-control': 'no-store' })
      res.end()
    })
  })
}

if (import.meta.main) {
  if (process.argv[2] === '--staging') androidGateway(staging).listen(8787, '0.0.0.0')
  else androidGateway(process.argv[2]).listen(8787, '127.0.0.1')
}
