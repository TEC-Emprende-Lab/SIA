import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
const shell = readFileSync(new URL('../app/components/authenticated-shell.tsx', import.meta.url), 'utf8')
assert.match(shell, /installRoleTransport\(\)/)
assert.match(shell, /initializeRole\(next\.me\.role\)/)
assert.match(shell, /<label[^>]*htmlFor="active-role"/)
assert.match(shell, /<select[^>]*id="active-role"/)
assert.match(shell, /available_roles\.length > 1/)
assert.match(shell, /location\.replace\('\/'\)/)
const bff = readFileSync(new URL('../app/lib/sia-bff.ts', import.meta.url), 'utf8')
assert.doesNotMatch(bff, /response\.arrayBuffer\(\)/)
assert.match(bff, /new NextResponse\(response\.body/)
console.log('role shell and streaming: ok')
