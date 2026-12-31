import test from 'node:test'
import assert from 'node:assert/strict'
import { once } from 'node:events'
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'
import { androidGateway } from '../kubernetes/apps/unfold-staging/edge/android/android-gateway.mjs'

test('Android approval, project access and revocation through the local Unfold fixture', {
  skip: !process.env.UNFOLD_SOURCE
}, async t => {
  const fixtures = pathToFileURL(resolve(process.env.UNFOLD_SOURCE, 'apps/unfold/test') + '/')
  const { request } = await import(new URL('api-support.ts', fixtures))
  const { signInForEditor, workbench } = await import(new URL('oidc-support.ts', fixtures))
  const { server, idp } = await workbench(t)
  const gateway = androidGateway(server.url).listen(0, '127.0.0.1')
  await once(gateway, 'listening')
  t.after(() => gateway.close())
  const url = 'http://127.0.0.1:' + gateway.address().port + '/android/v1'
  const login = await request(url, '/api/auth/editor', { method: 'POST', body: { client: 'android' }, csrf: false })
  assert.equal(login.status, 200)
  const { code, secret } = login.body
  assert.ok(login.body.url === server.url + '/api/auth/oidc?editor=' + code)
  const browser = await signInForEditor(login.body.url, idp)
  const approved = await request(server.url, '/api/editor-requests/' + code + '/approve', { method: 'POST', cookie: browser.cookie })
  assert.equal(approved.status, 200)
  const ready = await request(url, '/api/auth/editor/' + code, { method: 'POST', body: { secret }, csrf: false })
  assert.equal(ready.status, 200)
  const headers = { authorization: 'Bearer ' + ready.body.token }
  const projects = () => request(url, '/api/client-projects', { headers })
  const directory = await projects()
  assert.equal(directory.status, 200)
  assert.ok(Array.isArray(directory.body.tenants))
  const inaccessible = await request(url, '/api/client-projects/cp-ffffffffffff', { headers })
  assert.ok([403, 404].includes(inaccessible.status))
  const logout = await request(url, '/api/logout', { method: 'POST', headers, body: {} })
  assert.equal(logout.status, 200)
  assert.equal((await projects()).status, 401)
})

test('a project stays private from a second tenant with a valid editor credential', {
  skip: !process.env.UNFOLD_SOURCE
}, async t => {
  const fixtures = pathToFileURL(resolve(process.env.UNFOLD_SOURCE, 'apps/unfold/test') + '/')
  const { application, request } = await import(new URL('api-support.ts', fixtures))
  const { Auth } = await import(new URL('../src/auth.ts', fixtures))
  const server = await application('live', config => { config.tenancy = { enforce: true } })
  t.after(() => server.close())
  const auth = new Auth(server.app.store, server.config)
  const account = tenant => {
    server.app.store.addUser({ id: tenant, name: tenant, role: 'operator', passwordHash: '',
      memberships: [{ kind: 'tenant', tenant, role: 'developer' }] })
    return { authorization: 'Bearer ' + auth.exchangeEditor(tenant, 'Unfold Remote for Android').token }
  }
  const owner = account('owner')
  const other = account('other')
  const created = await request(server.url, '/api/client-projects', {
    method: 'POST', cookie: auth.issue({ id: 'owner', name: 'owner', role: 'operator' }).cookie.split(';')[0], body: { tenant: 'owner', name: 'Private' }
  })
  assert.equal(created.status, 201)
  const gateway = androidGateway(server.url).listen(0, '127.0.0.1')
  await once(gateway, 'listening')
  t.after(() => gateway.close())
  const url = 'http://127.0.0.1:' + gateway.address().port + '/android/v1'
  const path = '/api/client-projects/' + created.body.project.id
  assert.equal((await request(url, path, { headers: owner })).status, 200)
  assert.equal((await request(url, path, { headers: other })).status, 404)
  const list = await request(url, '/api/client-projects', { headers: other })
  assert.deepEqual(list.body.tenants.map(group => [group.tenant, group.projects.length]), [['other', 0]])
})
