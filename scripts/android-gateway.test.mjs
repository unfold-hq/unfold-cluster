import test from 'node:test'
import assert from 'node:assert/strict'
import { once } from 'node:events'
import { createServer } from 'node:http'
import { androidGateway } from '../kubernetes/apps/unfold-staging/edge/android/android-gateway.mjs'

async function local(t, server) {
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  t.after(() => server.close())
  return 'http://127.0.0.1:' + server.address().port
}

test('only the phone API reaches the fixed local server', async t => {
  const calls = []
  const upstream = await local(t, createServer((req, res) => {
    calls.push([req.method, req.url, req.headers['x-forwarded-for']])
    res.writeHead(200, { 'content-type': 'application/json', 'set-cookie': 'example=unused' })
    res.end('{}')
  }))
  const base = await local(t, androidGateway(upstream)) + '/android/v1/api'
  const headers = { authorization: 'Bearer vle_' + 'a'.repeat(43), 'x-unfold-request': '1', 'content-type': 'application/json' }
  const post = (path, body, h = headers) => fetch(base + path, { method: 'POST', headers: h, body: JSON.stringify(body) })
  const directory = { version: 1, op: 'portable', protocol: 1, action: 'directory' }
  assert.equal((await fetch(base + '/client-projects')).status, 401)
  assert.equal((await fetch(base + '/client-projects', { headers: { ...headers, cookie: 'example=unused' } })).status, 403)
  assert.equal((await fetch(base + '/client-projects?all=true', { headers })).status, 404)
  assert.equal((await post('/client-projects', {})).status, 405)
  assert.equal((await post('/auth/editor/exchange', {}, {})).status, 404)
  assert.equal((await post('/auth/editor', { client: 'other' }, { 'content-type': 'application/json' })).status, 403)
  assert.equal((await post('/desktop-chats', { ...directory, action: 'register' })).status, 403)
  assert.equal((await post('/desktop-chats', { ...directory, workspace: 'other' })).status, 403)
  assert.equal((await post('/desktop-chats', directory, { ...headers, 'x-unfold-request': '0' })).status, 403)
  assert.equal((await post('/desktop-chats', directory, { ...headers, origin: 'https://other.example' })).status, 403)
  assert.equal((await post('/desktop-chats', { text: 'a'.repeat(100000) })).status, 413)
  assert.deepEqual(calls, [])
  const ok = await post('/desktop-chats', directory, { ...headers, 'x-forwarded-for': '192.0.2.1' })
  assert.equal(ok.status, 200)
  assert.equal(ok.headers.get('set-cookie'), null)
  assert.equal(ok.headers.get('cache-control'), 'no-store')
  assert.deepEqual(calls, [['POST', '/api/desktop-chats', undefined]])
})

test('redirects never carry the authorization to a different address', async t => {
  let reached = false
  const destination = await local(t, createServer((req, res) => { reached = true; res.end() }))
  const upstream = await local(t, createServer((req, res) => {
    res.writeHead(307, { location: destination })
    res.end()
  }))
  const base = await local(t, androidGateway(upstream))
  const reply = await fetch(base + '/android/v1/api/client-projects', { headers: { authorization: 'Bearer vle_' + 'a'.repeat(43) } })
  assert.equal(reply.status, 502)
  assert.equal(reached, false)
})

test('ticket starts have their own limit and cannot exhaust normal polling capacity', async t => {
  const upstream = await local(t, createServer((req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end('{}')
  }))
  const base = await local(t, androidGateway(upstream)) + '/android/v1/api'
  for (let i = 0; i < 7; ++i) {
    const started = await fetch(base + '/auth/editor', {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ client: 'android' })
    })
    assert.equal(started.status, i < 6 ? 200 : 429)
  }
  const poll = await fetch(base + '/auth/editor/abcdefghijkl', {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ secret: 'a'.repeat(43) })
  })
  assert.equal(poll.status, 200)
})
