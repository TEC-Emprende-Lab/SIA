import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../app/api/sia/entrepreneurships/[entrepreneurshipId]/documents/route.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText
class NextResponse extends Response { static json(data, init) { return Response.json(data, init) } }
const exports = {}
const deps = {
  'next/server': { NextResponse },
  '../../../../../lib/active-role-header': { forwardActiveRole: h => ({ 'X-SIA-Active-Role': h.get('X-SIA-Active-Role') }) },
  '../../../../../lib/sia-bff': { apiBaseUrl: () => 'http://api.invalid', readSiaBearer: async () => ({ token: 'jwt' }) },
}
new Function('require', 'exports', code)(name => deps[name], exports)
let observed
const oldFetch = globalThis.fetch
globalThis.fetch = async (_, init) => { observed = init; return new Response('{}') }
try {
  const request = new Request('http://local/api/sia/doc', { method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=x', 'X-SIA-Active-Role': 'Gestor' }, body: 'payload' })
  const body = request.body
  const response = await exports.POST(request, { params: Promise.resolve({ entrepreneurshipId: '12345678-1234-1234-1234-123456789abc' }) })
  assert.equal(response.status, 200)
  assert.equal(observed.body, body, 'la carga debe retransmitirse por stream')
  assert.equal(observed.duplex, 'half')
  assert.equal(observed.headers['X-SIA-Active-Role'], 'Gestor')
} finally { globalThis.fetch = oldFetch }
console.log('document upload streaming: ok')
