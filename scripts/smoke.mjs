import assert from 'node:assert/strict'

const [webUrl = 'http://127.0.0.1:5173', apiUrl = 'http://127.0.0.1:8000'] = process.argv.slice(2)
const expected = { status: 'ok', service: 'content-platform-api' }

async function get(url) {
  const response = await fetch(url, { signal: AbortSignal.timeout(5000) })
  assert.equal(response.status, 200, url.toString())
  return response
}

const page = await get(new URL('/', webUrl))
assert.match(await page.text(), /<title>筑作<\/title>/)

const direct = await get(new URL('/api/v1/health', apiUrl))
assert.deepEqual(await direct.json(), expected)

const proxied = await get(new URL('/api/v1/health', webUrl))
assert.deepEqual(await proxied.json(), expected)

console.log('PASS: frontend HTML, direct API, and frontend-to-API proxy')
