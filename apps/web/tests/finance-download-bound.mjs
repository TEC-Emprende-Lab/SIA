import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
const source = readFileSync(new URL('../app/lib/finanzas.ts', import.meta.url), 'utf8')
assert.doesNotMatch(source, /response\.blob\(\)/, 'descargas deben limitar memoria')
assert.match(source, /MAX_FINANCE_PDF_BYTES/)
assert.match(source, /reader\.cancel\(/)
console.log('finance download bound: ok')
