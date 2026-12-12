const KEY = 'sia-active-role'
const MUTATION_KEY = 'sia-active-role-mutation-pending'
const ROLES = ['Coordinadora', 'Gestor', 'Emprendedor']

type Store = Pick<Storage, 'getItem' | 'setItem'>
type Fetcher = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>

export function createRoleTransport(storage: Store, fetcher: Fetcher) {
  let role = ''
  let storageUnavailable = false
  let uncertainMutation = false
  try {
    role = storage.getItem(KEY) ?? ''
    uncertainMutation = storage.getItem(MUTATION_KEY) === '1'
  } catch { storageUnavailable = true }
  let pending = 0
  let switching = false
  let activeMutations = 0
  return {
    role: () => role,
    initialize(next: string): boolean {
      if (storageUnavailable || !ROLES.includes(next) || (role && role !== next)) return false
      try { storage.setItem(KEY, next); role = next; return true } catch { return false }
    },
    returnToPrimary(): boolean {
      if (pending || switching || uncertainMutation || storageUnavailable) return false
      try { storage.setItem(KEY, '') } catch { return false }
      switching = true
      return true
    },
    switchRole(next: string): boolean {
      if (pending || switching || uncertainMutation || !ROLES.includes(next)) return false
      try { storage.setItem(KEY, next) } catch { return false }
      switching = true
      return true
    },
    async fetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
      if (!role && String(input) !== '/api/sia/me') throw new Error('Rol activo no establecido')
      if (switching) throw new Error('Cambio de rol en curso')
      if (storageUnavailable) throw new Error('Almacenamiento de rol no disponible')
      const headers = new Headers(init.headers ?? (input instanceof Request ? input.headers : undefined))
      if (role) headers.set('X-SIA-Active-Role', role)
      else headers.delete('X-SIA-Active-Role')
      const method = (init.method ?? (input instanceof Request ? input.method : 'GET')).toUpperCase()
      const mutation = method !== 'GET' && method !== 'HEAD'
      if (mutation) {
        try { storage.setItem(MUTATION_KEY, '1') } catch { throw new Error('Almacenamiento de rol no disponible') }
        activeMutations++
      }
      pending++
      let settled = false
      const finish = (uncertain = false) => {
        if (settled) return
        settled = true
        if (mutation) {
          if (uncertain) uncertainMutation = true
          activeMutations--
          if (!activeMutations && !uncertainMutation) {
            try { storage.setItem(MUTATION_KEY, '0') } catch { uncertainMutation = true }
          }
        }
        pending--
      }
      try {
        const response = await fetcher(input, { ...init, headers })
        if (mutation && response.status >= 500) uncertainMutation = true
        if (!response.body) { finish(); return response }
        const reader = response.body.getReader()
        const body = new ReadableStream<Uint8Array>({
          async pull(controller) {
            try {
              const chunk = await reader.read()
              if (chunk.done) { finish(); controller.close() }
              else controller.enqueue(chunk.value)
            } catch (error) { finish(true); controller.error(error) }
          },
          async cancel(reason) {
            // A cancelled mutation may already have committed on the server.
            finish(true)
            await reader.cancel(reason)
          },
        }, { highWaterMark: 0 })
        const result = new Response(body, { status: response.status, statusText: response.statusText, headers: response.headers })
        // Cloning tees streams and permits an untracked branch to outlive the role lock.
        result.clone = () => { throw new TypeError('No se puede clonar una respuesta protegida por rol') }
        return result
      } catch (error) {
        finish(true)
        throw error
      }
    },
  }
}

let transport: ReturnType<typeof createRoleTransport> | undefined
function currentTransport() {
  if (!transport) {
    const storage: Store = {
      getItem: key => window.sessionStorage.getItem(key),
      setItem: (key, value) => window.sessionStorage.setItem(key, value),
    }
    transport = createRoleTransport(storage, window.fetch.bind(window))
  }
  return transport
}
export function siaFetch(input: RequestInfo | URL, init?: RequestInit) { return currentTransport().fetch(input, init) }
export function selectedRole() { return currentTransport().role() }
export function returnToPrimary() { return currentTransport().returnToPrimary() }
export function switchRole(role: string) { return currentTransport().switchRole(role) }

export function initializeRole(role: string) { return currentTransport().initialize(role) }
let installed = false
export function installRoleTransport() {
  if (installed) return
  const original = window.fetch.bind(window)
  const active = currentTransport()
  window.fetch = (input, init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const parsed = new URL(url, window.location.href)
    return parsed.origin === window.location.origin && parsed.pathname.startsWith('/api/sia/')
      ? active.fetch(input, init) : original(input, init)
  }
  installed = true
}
