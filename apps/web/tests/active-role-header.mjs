import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../app/lib/active-role-header.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText
const exports = {}
new Function('exports', code)(exports)
assert.deepEqual(exports.forwardActiveRole(new Headers({ 'X-SIA-Active-Role': 'Gestor' })), { 'X-SIA-Active-Role': 'Gestor' })
assert.deepEqual(exports.forwardActiveRole(new Headers()), {})
console.log('active-role header: ok')
