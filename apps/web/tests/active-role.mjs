import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../app/lib/identity.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText
const exports = {}
new Function('exports', code)(exports)
const me = { id: 'u', clerk_user_id: 'clerk', email: 'a@example.com', role: 'Gestor', created_at: '2026-01-01', available_roles: ['Gestor', 'Coordinadora'] }
const parse = (body) => exports.identityFromResponse(new Response(JSON.stringify(body), { status: 200 }))
assert.equal((await parse(me)).status, 'ready')
assert.equal((await parse({ ...me, available_roles: ['Coordinadora'] })).status, 'error', 'el rol activo debe estar autorizado')
assert.equal((await parse({ ...me, available_roles: [] })).status, 'error', 'la lista no puede estar vacía')
assert.equal((await parse({ ...me, available_roles: ['Gestor', 'desconocido'] })).status, 'error', 'no aceptar roles desconocidos')
console.log('active-role identity: ok')

const forbidden = new Response(JSON.stringify({ detail: 'rol revocado' }), { status: 403 })
assert.equal((await exports.identityFromResponse(forbidden)).status, 'forbidden')
assert.equal(forbidden.bodyUsed, true, 'la respuesta 403 se consume antes de permitir recuperación')
