import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'

const [operation, apiUrl, manifestPath] = process.argv.slice(2)
const root = apiUrl + '/api/v1/mock/workspace'
const digest = data => createHash('sha256').update(data).digest('hex')
let cookie, csrf

async function request(path, status = 200, method = 'GET', payload, mime = 'application/json') {
  const headers = {}
  if (cookie) headers.Cookie = cookie
  if (csrf) headers['X-CSRF-Token'] = csrf
  if (payload !== undefined) headers['Content-Type'] = mime
  const body = payload === undefined || mime !== 'application/json' ? payload : JSON.stringify(payload)
  const response = await fetch(root + path, { method, headers, body, signal: AbortSignal.timeout(30000) })
  assert.equal(response.status, status, method + ' ' + path + ': ' + (response.status === status ? '' : await response.text()))
  return response
}

async function login() {
  const accounts = await (await request('/accounts')).json()
  const id = accounts.items.find(account => account.role === 'operator').id
  const response = await request('/auth/login', 200, 'POST', { account_id: id })
  cookie = response.headers.getSetCookie()[0].split(';')[0]
  csrf = (await response.json()).csrf_token
}

async function mediaHashes(id) {
  return Object.fromEntries(await Promise.all(['file', 'thumbnail'].map(async variant => {
    const response = await request('/materials/' + id + '/' + variant)
    const bytes = Buffer.from(await response.arrayBuffer())
    assert.ok(bytes.length > 0)
    return [variant, digest(bytes)]
  })))
}

async function prepare() {
  await login()
  const directory = await (await request('/settings/users')).json()
  const ip = directory.ips[0].id
  const author = await (await request('/settings/users', 201, 'POST', {
    username: 'mock_restore_author', display_name: '【测试】恢复演练编导', enabled: true, roles: ['author'], ip_ids: [ip],
  })).json()

  const image = await readFile(new URL('../backend/mocks/media/mock-overview.png', import.meta.url))
  const uploadBody = { ip_id: ip, filename: 'recovery-fixture.png', kind: 'image',
    tags: ['恢复演练'], mime: 'image/png', size: image.length, hashes: [digest(image)] }
  const began = await (await request('/material-uploads', 200, 'POST', uploadBody)).json()
  assert.deepEqual(began.received, [])
  const uploadPath = '/material-uploads/' + began.id
  await request(uploadPath + '/complete', 409, 'POST')
  await request(uploadPath + '/parts/1', 204, 'PUT', image, 'application/octet-stream')
  await login()
  const resumed = await (await request('/material-uploads', 200, 'POST', uploadBody)).json()
  assert.equal(resumed.id, began.id)
  assert.deepEqual(resumed.received, [1])
  const completed = await (await request(uploadPath + '/complete', 200, 'POST')).json()
  assert.equal(completed.id, began.id)
  const listing = await (await request('/scripts?ip_id=' + ip)).json()
  const existing = await (await request('/scripts/' + listing.items[0].id)).json()
  const script = await (await request('/scripts', 201, 'POST', {
    ip_id: ip, title: '【测试】恢复后的素材引用', content: existing.draft_content,
    materials: [{ material_id: began.id, usage_position: '片头' }],
  })).json()
  const hashes = await mediaHashes(began.id)
  assert.equal(hashes.file, digest(image))
  await writeFile(manifestPath, JSON.stringify({ ip, author: author.id, material: began.id, script: script.id, hashes }))
  console.log('PASS: 模拟账号和素材入库，重新登录后续传，记录原件和缩略图 SHA-256')
}

async function verify() {
  const expected = JSON.parse(await readFile(manifestPath, 'utf8'))
  await login()
  const directory = await (await request('/settings/users')).json()
  const author = directory.items.find(account => account.id === expected.author)
  assert.deepEqual(author.roles, ['author'])
  assert.deepEqual(author.ip_ids, [expected.ip])
  const script = await (await request('/scripts/' + expected.script)).json()
  assert.equal(script.materials[0].material_id, expected.material)
  const logs = await (await request('/settings/audit?object_id=' + expected.author)).json()
  assert.ok(logs.items.some(row => row.action === 'workspace.user_create' &&
    row.access_change.after.ip_ids.includes(expected.ip)))
  assert.deepEqual(await mediaHashes(expected.material), expected.hashes)
  console.log('PASS: 恢复后账号授权、审计、脚本素材引用及两份文件的 SHA-256 一致')
}

if (operation === 'prepare') await prepare()
else if (operation === 'verify') await verify()
else throw new Error('Expected prepare or verify.')
