// Test-only: execute actual BFF modules with only Clerk and Next request context substituted.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('/app/apps/web/node_modules/typescript')
const { NextResponse } = require('/app/apps/web/node_modules/next/server')
const crypto = require('node:crypto')
const root = '/src/apps/web/app'
let currentHeaders = new Headers()
let token
const encode = v => Buffer.from(JSON.stringify(v)).toString('base64url')
function jwt(secret) {
  const now = Math.floor(Date.now() / 1000)
  const unsigned = `${encode({alg:'HS256',typ:'JWT'})}.${encode({sub:'synthetic-sub',email:'test@example.org',email_verified:true,iss:'synthetic-issuer',aud:'sia',iat:now,exp:now+600})}`
  return `${unsigned}.${crypto.createHmac('sha256',secret).update(unsigned).digest('base64url')}`
}
token = jwt('synthetic-only-key-not-for-production-123456')
const cache = new Map()
function load(path) {
  if (cache.has(path)) return cache.get(path)
  const exports = {}; cache.set(path, exports)
  const code = ts.transpileModule(fs.readFileSync(path, 'utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText
  function req(name) {
    if (name === '@clerk/nextjs/server') return {auth:async()=>({userId:'synthetic-sub',sessionId:'synthetic-session'}),clerkClient:async()=>({sessions:{getToken:async()=>({jwt:token})}})}
    if (name === 'next/server') return {NextResponse}
    if (name === 'next/headers') return {headers:async()=>currentHeaders}
    if (name.startsWith('.')) return load(require('node:path').resolve(require('node:path').dirname(path),name)+'.ts')
    return require(name)
  }
  new Function('exports','require',code)(exports,req)
  return exports
}
const me = load(root+'/api/sia/me/route.ts')
const users = load(root+'/api/sia/users/route.ts')
async function request(route, role) {
  currentHeaders = new Headers(role ? {'X-SIA-Active-Role':role} : {})
  const response = await route.GET(new Request('http://bff.test/',{headers:currentHeaders}))
  return {status:response.status, body:await response.json()}
}
;(async()=>{
  const phase = process.argv[2]
  let r = await request(me)
  assert.equal(r.status,200); assert.equal(r.body.role,'Gestor')
  if (phase === 'before') {
    assert.deepEqual(r.body.available_roles,['Coordinadora','Gestor'])
    r=await request(users); assert.equal(r.status,403)
    r=await request(me,'Coordinadora'); assert.equal(r.status,200); assert.equal(r.body.role,'Coordinadora')
    r=await request(users,'Coordinadora'); assert.equal(r.status,200); assert.equal(r.body[0].id,'synthetic-user')
    r=await request(me,'Emprendedor'); assert.equal(r.status,403)
    token = jwt('invalid-signature-key-xxxxxxxxxxxxxxxxxxxxxx')
    r=await request(me,'Coordinadora'); assert.equal(r.status,401)
    console.log('PASS before: legacy role, denied list, granted role and list, ungranted role rejected, invalid JWT rejected')
  } else if (phase === 'after') {
    assert.deepEqual(r.body.available_roles,['Gestor'])
    r=await request(me,'Coordinadora'); assert.equal(r.status,403)
    r=await request(users,'Coordinadora'); assert.equal(r.status,403)
    r=await request(me,'Gestor'); assert.equal(r.status,200); assert.equal(r.body.role,'Gestor')
    r=await request(users,'Gestor'); assert.equal(r.status,403)
    console.log('PASS after: revoked role absent and denied on me and users; legacy role retained and list forbidden')
  } else throw Error('invalid phase')
})().catch(e=>{console.error(e);process.exitCode=1})
