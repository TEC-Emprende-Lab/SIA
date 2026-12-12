import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'
const source = readFileSync(new URL('../app/lib/role-transport.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText
const exports = {}
new Function('exports', code)(exports)
const values = new Map()
const storage = { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,v) }
let release
const transport = exports.createRoleTransport(storage, async (_input, init) => {
  assert.equal(init.headers.get('X-SIA-Active-Role'), 'Gestor')
  return new Response(new ReadableStream({ start(c) { release = () => { c.enqueue(new TextEncoder().encode('ok')); c.close() } } }))
})
assert.equal(transport.initialize('Gestor'), true)
const response = await transport.fetch('/api/sia/me')
assert.equal(transport.switchRole('Coordinadora'), false, 'una respuesta sin consumir bloquea el cambio')
release()
assert.equal(await response.text(), 'ok')
assert.equal(transport.switchRole('Coordinadora'), true)
const restored = exports.createRoleTransport(storage, async () => new Response())
assert.equal(restored.role(), 'Coordinadora')
const uncertainStore = new Map()
const uncertainStorage = { getItem: k => uncertainStore.get(k) ?? null, setItem: (k,v) => uncertainStore.set(k,v) }
const uncertain = exports.createRoleTransport(uncertainStorage, async () => { throw new Error('network') })
assert.equal(uncertain.initialize('Gestor'), true)
await assert.rejects(uncertain.fetch('/api/sia/users', { method: 'POST' }))
assert.equal(uncertain.switchRole('Coordinadora'), false)
assert.equal(exports.createRoleTransport(uncertainStorage, async () => new Response()).switchRole('Coordinadora'), false, 'la incertidumbre sobrevive recarga')
const broken = exports.createRoleTransport({ getItem() { throw Error() }, setItem() { throw Error() } }, async () => new Response())
assert.equal(broken.initialize('Gestor'), false)
await assert.rejects(broken.fetch('/api/sia/me'))
console.log('role transport: ok')

const revokedStore = new Map([['sia-active-role', 'Gestor']])
const revokedStorage = { getItem: k => revokedStore.get(k) ?? null, setItem: (k,v) => revokedStore.set(k,v) }
const revoked = exports.createRoleTransport(revokedStorage, async () => new Response(null, { status: 403 }))
assert.equal((await revoked.fetch('/api/sia/me')).status, 403)
assert.equal(revoked.role(), 'Gestor', 'no cambia silenciosamente')
assert.equal(revoked.returnToPrimary(), true)
assert.equal(exports.createRoleTransport(revokedStorage, async () => new Response()).role(), '')
assert.equal(uncertain.returnToPrimary(), false, 'no ignora mutaciones inciertas')
