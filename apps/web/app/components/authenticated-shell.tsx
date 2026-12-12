'use client'

import { SignOutButton, useAuth } from '@clerk/nextjs'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Bell, FolderOpen, Home, Mail, Users, type LucideIcon } from 'lucide-react'

import {
  identityForbiddenMessage,
  identityFromResponse,
  isSiaRole,
  type IdentityState,
  type Me,
} from '../lib/identity'
import { initializeRole, installRoleTransport, returnToPrimary, selectedRole, switchRole } from '../lib/role-transport'
import { canOpenSection, navigationGroups, ROLE_SCOPE, sectionForPath } from '../lib/navigation'
import styles from './shell.module.css'
import { SessionHeader } from './session-header'
import { SiaBrand } from './sia-brand'
import { PublicHome } from './public-home'
import { LoadingState, SkeletonBar } from './ui/loading-state'

const ReadyIdentityContext = createContext<Me | null>(null)

const NAVIGATION_ICONS: Record<string, LucideIcon> = {
  Inicio: Home,
  Expediente: FolderOpen,
  Bandeja: Bell,
  Invitaciones: Mail,
  Usuarios: Users,
}

export function useMe(): Me {
  const me = useContext(ReadyIdentityContext)
  if (!me) {
    throw new Error('useMe debe usarse dentro del shell autenticado')
  }
  return me
}

function SessionNotice({ children }: { children: ReactNode }) {
  return <main className={styles.notice}>{children}</main>
}

function SessionSkeleton({ label, chrome }: { label: string; chrome: boolean }) {
  let layout: Record<'shell' | 'sidebar' | 'content' | 'topbar' | 'page' | 'placeholder', string | undefined> = {
    shell: 'app-shell',
    sidebar: 'sidebar',
    content: 'main-area',
    topbar: 'topbar',
    page: 'page',
    placeholder: 'project-page-loading',
  }
  if (chrome) {
    layout = {
      shell: styles.shell,
      sidebar: styles.nav,
      content: styles.contentArea,
      topbar: styles.topbar,
      page: styles.main,
      placeholder: styles.skeletonContent,
    }
  }

  return (
    <main>
      <LoadingState label={label}>
        <div className={layout.shell}>
          <div className={layout.sidebar}>
            <div className={styles.skeletonBrand}>
              <SkeletonBar size="short" />
              <SkeletonBar />
            </div>
            <div className={styles.skeletonNav}>
              <SkeletonBar />
              <SkeletonBar size="text" />
              <SkeletonBar />
              <SkeletonBar />
            </div>
          </div>
          <div className={layout.content}>
            <div className={[layout.topbar, styles.skeletonTopbar].filter(Boolean).join(' ')}>
              <SkeletonBar />
              <SkeletonBar size="short" />
            </div>
            {!chrome && <div className="project-context">
              <div>
                <span className="project-symbol" />
                <div className="project-context-placeholder">
                  <SkeletonBar />
                  <SkeletonBar size="text" />
                </div>
              </div>
            </div>}
            <div className={layout.page}>
              <div className={layout.placeholder}>
                <SkeletonBar />
                <SkeletonBar size="text" />
              </div>
            </div>
          </div>
        </div>
      </LoadingState>
    </main>
  )
}

export function StatusPanel({
  status,
  title,
  description,
  heading = 'h1',
}: {
  status: 'empty' | 'forbidden' | 'error' | 'missing'
  title: string
  description: string
  heading?: 'h1' | 'h2'
}) {
  const Title = heading
  return (
    <section className={styles.panel} data-status={status} role={status === 'error' ? 'alert' : 'status'}>
      <Title>{title}</Title>
      <p>{description}</p>
    </section>
  )
}

export function EmptyState({ title, description }: { title: string; description: string }) {
  return <StatusPanel status="empty" title={title} description={description} />
}

function IdentityStatus({ state }: { state: Exclude<IdentityState, { status: 'loading' | 'ready' }> }) {
  const [recoveryError, setRecoveryError] = useState('')
  if (state.status === 'forbidden') {
    return (
      <SessionNotice>
        <p>{identityForbiddenMessage()}</p>
        {selectedRole() && <button className="btn secondary" onClick={() => {
          if (returnToPrimary()) window.location.replace('/')
          else setRecoveryError('No se puede cambiar de rol: espera a que terminen las solicitudes. Si una operación quedó incierta, verifica su resultado antes de abrir una pestaña nueva.')
        }}>Volver al rol principal</button>}
        {recoveryError && <p role="alert">{recoveryError}</p>}
        <SignOutButton redirectUrl="/sign-in"><button className="btn secondary">Usar otra cuenta</button></SignOutButton>
      </SessionNotice>
    )
  }
  return (
    <SessionNotice>
      <p role="alert">{state.message}</p>
    </SessionNotice>
  )
}

export function SignedOutNotice() {
  return <PublicHome />
}

export function WorkspaceHome() {
  const me = useMe()
  const role = typeof me.role === 'string' ? me.role : ''
  const sections = navigationGroups(role)
  if (sections.length === 0) {
    return (
      <EmptyState
        title="Sin secciones"
        description="No hay secciones de trabajo para este rol."
      />
    )
  }
  const scope = isSiaRole(role) ? `${ROLE_SCOPE[role]}. ` : ''
  return (
    <EmptyState
      title="Sin expediente abierto"
      description={`${scope}Elige Expediente en la navegación para continuar.`}
    />
  )
}

export function AuthenticatedShell({ children, chrome = true }: { children: ReactNode; chrome?: boolean }) {
  const { isLoaded, isSignedIn, sessionId } = useAuth()
  const pathname = usePathname()
  const [roleError, setRoleError] = useState('')
  const [sessionReady, setSessionReady] = useState(false)
  const [state, setState] = useState<IdentityState>({ status: 'loading' })
  const [loadedSession, setLoadedSession] = useState<string | null | undefined>(undefined)

  useEffect(() => {
    setSessionReady(true)
  }, [])

  useEffect(() => {
    if (!sessionReady || !isLoaded || !isSignedIn) {
      return
    }
    let cancelled = false
    async function load() {
      try {
        installRoleTransport()
        const response = await fetch('/api/sia/me')
        const next = await identityFromResponse(response)
        if (cancelled) return
        setLoadedSession(sessionId)
        if (next.status === 'ready' && !initializeRole(next.me.role)) {
          if (!cancelled) setState({ status: 'error', message: 'No se pudo confirmar el rol activo. Comprueba el almacenamiento de la pestaña y tus permisos.' })
          return
        }
        if (!cancelled) {
          setState(next)
        }
      } catch {
        if (!cancelled) {
          setLoadedSession(sessionId)
          setState({ status: 'error', message: 'No se pudo consultar la identidad SIA.' })
        }
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [sessionReady, isLoaded, isSignedIn, sessionId])

  if (!sessionReady || !isLoaded) {
    return <SessionSkeleton label="Cargando sesión…" chrome={chrome} />
  }
  if (!isSignedIn) {
    return <><SessionHeader /><SignedOutNotice /></>
  }
  if (state.status === 'loading' || loadedSession !== sessionId) {
    return <SessionSkeleton label="Consultando identidad SIA…" chrome={chrome} />
  }
  if (state.status === 'forbidden' || state.status === 'error') {
    return <IdentityStatus state={state} />
  }

  const role = typeof state.me.role === 'string' ? state.me.role : ''
  const section = sectionForPath(pathname)
  const allowed = section === null || canOpenSection(role, section)
  const groups = navigationGroups(role)

  const selector = state.me.available_roles.length > 1 ? (
    <div>
      <label htmlFor="active-role">Rol activo</label>{' '}
      <select id="active-role" value={role} onChange={event => {
        const next = event.target.value
        if (!state.me.available_roles.includes(next as typeof state.me.available_roles[number])) return
        if (switchRole(next)) window.location.replace('/')
        else setRoleError('No se puede cambiar de rol: espera a que terminen las solicitudes. Si una operación quedó incierta, verifica su resultado antes de abrir una pestaña nueva.')
      }}>
        {state.me.available_roles.map(item => <option key={item} value={item}>{item}</option>)}
      </select>
      {roleError && <p role="alert">{roleError}</p>}
    </div>
  ) : null

  if (!chrome) {
    return <ReadyIdentityContext.Provider value={state.me}>{selector}{children}</ReadyIdentityContext.Provider>
  }

  return (
    <ReadyIdentityContext.Provider value={state.me}>
      <div className={styles.shell}>
        <a className={styles.skip} href="#contenido-sia">
          Saltar al contenido
        </a>
        <aside className={styles.nav}>
          <SiaBrand />
          <div className={styles.identity}>
            <span className={styles.identityAvatar} aria-hidden="true">{state.me.email.slice(0, 1).toUpperCase()}</span>
            <div>
              <strong>{state.me.email}</strong>
              <span>{role}</span>
              {selector}
              {isSiaRole(role) ? <small className={styles.scope}>{ROLE_SCOPE[role]}</small> : null}
            </div>
          </div>
          <nav aria-label="Navegación SIA">
            <div className={styles.links}>
              <Link href="/" aria-current={pathname === '/' ? 'page' : undefined} className={styles.link}>
                <Home size={17} strokeWidth={1.6} aria-hidden="true" />
                Inicio
              </Link>
            </div>
            {groups.map((group) => (
              <div key={group.label}>
                <p className={styles.groupLabel}>{group.label}</p>
                <div className={styles.links}>
                  {group.sections.map((item) => {
                    const current = pathname === item.href || pathname.startsWith(`${item.href}/`)
                    const Icon = NAVIGATION_ICONS[item.label] ?? FolderOpen
                    return (
                      <Link
                        key={item.href}
                        href={item.href}
                        className={styles.link}
                        aria-current={current ? 'page' : undefined}
                      >
                        <Icon size={17} strokeWidth={1.6} aria-hidden="true" />
                        {item.label}
                      </Link>
                    )
                  })}
                </div>
              </div>
            ))}
          </nav>
        </aside>
        <div className={styles.contentArea}>
          <header className={styles.topbar}>
            <div className={styles.breadcrumb}>
              <Link href="/expediente">Expedientes</Link>
              {section ? <><span aria-hidden="true">/</span><b>{section.label}</b></> : <b>Inicio</b>}
            </div>
            <div className={styles.topActions}>
              <Link href="/bandeja" className={styles.notificationLink} aria-label="Abrir bandeja">
                <Bell size={17} strokeWidth={1.6} aria-hidden="true" /><span>Bandeja</span>
              </Link>
              <span className={styles.rolePill}>{role}</span>
            </div>
          </header>
          <main id="contenido-sia" className={styles.main}>
            {allowed ? (
              children
            ) : (
              <StatusPanel
                status="forbidden"
                title="Acceso no disponible"
                description="Tu rol no incluye esta sección."
              />
            )}
          </main>
        </div>
      </div>
    </ReadyIdentityContext.Provider>
  )
}
