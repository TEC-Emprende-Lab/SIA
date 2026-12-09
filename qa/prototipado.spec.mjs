import { randomUUID } from 'node:crypto'
import { appendFileSync, closeSync, constants, fstatSync, openSync, readFileSync } from 'node:fs'
import { isAbsolute } from 'node:path'
import { expect, test } from '@playwright/test'

const staging = 'https://sia.dev.neuroboard.app'
const roles = [
  ['Coordinadora', 'SIA_TEST_COORDINATOR_EMAIL'],
  ['Gestor', 'SIA_TEST_MANAGER_EMAIL'],
  ['Emprendedor', 'SIA_TEST_ENTREPRENEUR_EMAIL'],
]

async function signIn(page, role, email) {
  await page.goto('/sign-in', { waitUntil: 'domcontentloaded' })
  expect(new URL(page.url()).origin).toBe(staging)
  await page.waitForFunction(() => window.Clerk?.loaded)
  // Clerk Development accepts the fixed test code only for +clerk_test addresses.
  const authenticated = await page.evaluate(async (identifier) => {
    try {
      const signIn = window.Clerk.client.signIn
      const started = await signIn.create({ identifier, strategy: 'email_code' })
      const result = started.status === 'complete'
        ? started
        : await signIn.attemptFirstFactor({ strategy: 'email_code', code: '424242' })
      if (result.status !== 'complete' || !result.createdSessionId) return false
      await window.Clerk.setActive({ session: result.createdSessionId })
      return true
    } catch {
      return false
    }
  }, email)
  expect(authenticated, `Clerk Development no completó el acceso de ${role}`).toBe(true)
  const response = await page.request.get('/api/sia/me', { maxRedirects: 0 })
  expect(response.status(), `Identidad SIA para ${role}: 403 indica que falta una invitación vigente`).toBe(200)
  const me = await response.json()
  expect(me.role).toBe(role)
  expect(me.email?.toLowerCase() === email.toLowerCase(), `La sesión no corresponde a la cuenta QA de ${role}`).toBe(true)
  return me
}

async function call(page, method, path, status, options = {}) {
  const response = await page.request.fetch(`/api/sia${path}`, {
    method,
    maxRedirects: 0,
    ...options,
  })
  const requestId = response.headers()['x-request-id']
  expect(response.status(), `${method} ${path}${requestId ? ` · request_id=${requestId}` : ''}`).toBe(status)
  if (status === 204 || status >= 400) return
  return response.json()
}

async function newCycle(page, name, title, record) {
  const project = await call(page, 'POST', '/entrepreneurships', 201, { data: { name } })
  record({ type: 'project', id: project.id, name })
  const enrollment = await call(page, 'POST', `/entrepreneurships/${project.id}/enrollments`, 201, {
    data: { program: 'Prototipado', enrolled_at: new Date().toISOString() },
  })
  const cycle = await call(page, 'POST', `/entrepreneurships/enrollments/${enrollment.id}/cycles`, 201, {
    data: { name: title },
  })
  record({ type: 'cycle', id: cycle.id, projectId: project.id, enrollmentId: enrollment.id })
  return { project, enrollment, cycle }
}

function openManifest(path, resume, verifyOnly) {
  if (!path) return { entries: [], record: () => {}, close: () => {} }
  if (!isAbsolute(path)) throw new Error('Usá una ruta absoluta fuera del repositorio para el inventario.')
  const flags = verifyOnly ? constants.O_RDONLY : resume ? constants.O_RDWR | constants.O_APPEND : constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL
  const fd = openSync(path, flags | constants.O_NOFOLLOW, 0o600)
  const stat = fstatSync(fd)
  if (!stat.isFile() || (stat.mode & 0o077) !== 0 || stat.uid !== process.getuid()) {
    closeSync(fd)
    throw new Error('El inventario debe ser un archivo privado del operador.')
  }
  const entries = (resume || verifyOnly) ? readFileSync(fd, 'utf8').trim().split('\n').map(line => JSON.parse(line)) : []
  return {
    entries,
    record: item => appendFileSync(fd, `${JSON.stringify({ environment: 'staging', synthetic: true, ...item })}\n`),
    close: () => closeSync(fd),
  }
}

function day(offset) {
  return new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10)
}

async function downloadPrivate(request, url) {
  try {
    if (new URL(url).protocol !== 'https:') throw new Error()
    const response = await request.get(url, { maxRedirects: 0 })
    return { status: response.status(), body: await response.body() }
  } catch {
    throw new Error('No fue posible descargar el archivo privado por HTTPS')
  }
}

test('US-PRO-001/002/003/004 · Prototipado con tres roles y aislamiento', async ({ browser, baseURL, request }) => {
  test.setTimeout(180_000)
  expect(baseURL === staging && process.env.SIA_QA_TARGET !== 'production', 'Las pruebas con escritura solo se ejecutan en staging').toBe(true)
  const emails = roles.map(([, key]) => {
    const email = process.env[key]?.trim()
    if (!email || !/^[^@+\s]+\+clerk_test@[^@\s]+$/i.test(email)) {
      throw new Error(`Configura ${key} con la cuenta sintética de Clerk Development (+clerk_test)`)
    }
    return email
  })
  expect(new Set(emails.map((email) => email.toLowerCase())).size, 'Una cuenta QA distinta por rol').toBe(3)

  const contexts = []
  const accounts = []
  const cleanup = []
  const manifestPath = process.env.SIA_FIXTURE_MANIFEST
  const resume = process.env.SIA_FIXTURE_RESUME === '1'
  const verifyOnly = process.env.SIA_FIXTURE_VERIFY === '1'
  if ((resume || verifyOnly) && !manifestPath) throw new Error('Falta el inventario privado de staging.')
  const manifest = openManifest(manifestPath, resume, verifyOnly)
  let scenarioFailed = false
  try {
    await test.step('Validar las tres identidades antes de crear datos', async () => {
      for (const [index, [role]] of roles.entries()) {
        const context = await browser.newContext({ baseURL: staging })
        contexts.push(context)
        const page = await context.newPage()
        const me = await signIn(page, role, emails[index])
        accounts.push({ page, me })
      }
    })
    const [{ page: coord }, { page: manager, me: reviewer }, { page: founder, me: owner }] = accounts
    if (verifyOnly) {
      expect(manifest.entries.every(entry => entry.environment === 'staging' && entry.synthetic === true)).toBe(true)
      const project = manifest.entries.find(entry => entry.type === 'project' && entry.name === 'Bruma Sensorial')
      const cycle = manifest.entries.find(entry => entry.type === 'cycle' && entry.projectId === project?.id)
      expect(cycle).toBeDefined()
      const team = `/entrepreneurships/${project.id}/assignments`
      await call(coord, 'GET', team, 200)
      await call(manager, 'GET', team, 200)
      await call(founder, 'GET', team, 403)
      for (const { page, me } of accounts) {
        await call(page, 'GET', `/cycles/${cycle.id}/seguimiento/canvas`, 200)
        await call(page, 'GET', `/cycles/${cycle.id}/finanzas/summary`, 200)
        const listing = await call(page, 'GET', '/entrepreneurships?limit=100', 200)
        if (listing.some(item => item.id === project.id)) {
          await page.goto(`/expediente/${project.id}/inscripciones/${cycle.enrollmentId}/ciclos/${cycle.id}`)
          await expect(page.getByRole('button', { name: /Bruma Sensorial/ }), me.role).toBeVisible()
        } else {
          const detail = await call(page, 'GET', `/entrepreneurships/${project.id}`, 200)
          expect(detail.id, me.role).toBe(project.id)
        }
      }
      return
    }
    const suffix = manifestPath ? '' : ` ${randomUUID().slice(0, 8)}`
    const name = `Bruma Sensorial${suffix}`
    const setup = async (name, title) => {
      if (!resume) return newCycle(coord, name, title, manifest.record)
      const project = manifest.entries.find(entry => entry.type === 'project' && entry.name === name)
      const tuple = manifest.entries.find(entry => entry.type === 'cycle' && entry.projectId === project?.id)
      expect(manifest.entries.every(entry => entry.environment === 'staging' && entry.synthetic === true)).toBe(true)
      expect(tuple, 'El expediente y ciclo deben estar en el inventario privado de staging').toBeDefined()
      const actual = await call(coord, 'GET', `/entrepreneurships/${project.id}`, 200)
      expect(actual.name).toBe(name)
      return { project, enrollment: { id: tuple.enrollmentId }, cycle: { id: tuple.id } }
    }
    const { project, enrollment, cycle } = await setup(name, 'Validación de sensores en túneles de cultivo')
    const other = await setup(`ReVeta Circular${suffix}`, 'Prueba de paneles acústicos de fibra recuperada')
    const team = `/entrepreneurships/${project.id}/assignments`
    const assignedTeam = await call(coord, 'GET', team, 200)
    for (const actor of [reviewer, owner]) {
      if (assignedTeam.some(item => item.role === actor.role && item.email === actor.email)) continue
      const assigned = await call(coord, 'POST', team, 201, {
        data: { user_id: actor.id, role: actor.role },
      })
      cleanup.push(() => call(coord, 'DELETE', `${team}/${assigned.id}`, 200))
    }
    const tracking = `/cycles/${cycle.id}/seguimiento`
    const otherTracking = `/cycles/${other.cycle.id}/seguimiento`

    await test.step('Comprobar Equipo, expediente visible y aislamiento en la API', async () => {
      const assignments = await call(manager, 'GET', team, 200)
      expect(assignments.map((item) => item.role).sort()).toEqual(['Emprendedor', 'Gestor'])
      await call(founder, 'GET', team, 403)
      for (const actor of [manager, founder]) {
        await call(actor, 'GET', `${tracking}/canvas`, 200)
        await call(actor, 'GET', `${otherTracking}/canvas`, 403)
        await call(actor, 'GET', `/cycles/${other.cycle.id}/finanzas/summary`, 403)
      }
      await manager.goto(`/expediente/${project.id}/inscripciones/${enrollment.id}/ciclos/${cycle.id}`)
      await expect(manager.getByRole('button', { name: new RegExp(name) })).toBeVisible()
    })

    const { objective, activity, evidence } = await test.step('Registrar avance y descargar evidencia privada', async () => {
      const canvas = await call(founder, 'GET', `${tracking}/canvas`, 200)
      const area = canvas.areas.find(({ key }) => key === 'mvp')
      expect(area, 'Área de producto mínimo viable').toBeDefined()
      const existingObjectives = await call(founder, 'GET', `${tracking}/objectives`, 200)
      const title = 'Calibrar la estación de humedad para viveros'
      const objective = existingObjectives.find(item => item.title === title) ?? await call(founder, 'POST', `${tracking}/objectives`, 201, {
        data: {
          title,
          area_id: area.id,
          deliverable: 'Protocolo de calibración y matriz de mediciones',
          description: 'Comparar tres estaciones LoRaWAN con un higrómetro de referencia durante siete días en dos túneles. Umbral de aceptación: error medio menor a 4 puntos de humedad relativa.',
        },
      })
      const activities = await call(founder, 'GET', `${tracking}/activities`, 200)
      const task = 'Medir deriva de sensores durante el ciclo nocturno'
      const activity = activities.find(item => item.title === task && item.objective_id === objective.id) ?? await call(founder, 'POST', `${tracking}/activities`, 201, {
        data: {
          title: task, objective_id: objective.id, responsible_id: owner.id,
          starts_on: day(-7), ends_on: day(-1),
        },
      })
      const file = Buffer.from('estacion,tunel,referencia_hr,lectura_hr\nBS-01,Norte,72.4,74.0\nBS-02,Norte,72.4,73.1\nBS-03,Sur,76.1,78.5\n')
      const evidenceTitle = 'Matriz de lecturas y desviación por túnel'
      const existingEvidence = await call(founder, 'GET', `${tracking}/evidence`, 200)
      let evidence = existingEvidence.find(item => item.title === evidenceTitle && item.activity_id === activity.id)
      if (!evidence) {
        const doc = await call(founder, 'POST', `/entrepreneurships/${project.id}/documents`, 201, {
          multipart: { file: { name: 'bruma-mediciones.csv', mimeType: 'text/csv', buffer: file } },
        })
        evidence = await call(founder, 'POST', `${tracking}/evidence`, 201, {
          data: { title: evidenceTitle, activity_id: activity.id, kind: 'file', document_id: doc.id },
        })
        expect(evidence.document_id).toBe(doc.id)
      }
      const access = await call(manager, 'GET', `/entrepreneurships/${project.id}/documents/${evidence.document_id}/access`, 200)
      const downloaded = await downloadPrivate(request, access.url)
      expect(downloaded.status).toBe(200)
      expect(downloaded.body.equals(file), 'El archivo descargado conserva el contenido').toBe(true)
      return { objective, activity, evidence }
    })

    await test.step('Devolver, corregir y aprobar el objetivo; verificar el cronograma', async () => {
      const path = `${tracking}/objectives/${objective.id}`
      const submit = async (revision) => call(founder, 'POST', `${path}/submit`, 200, {
        data: { expected_revision: revision },
      })
      const latest = async () => (await call(founder, 'GET', `${tracking}/objectives`, 200)).find(({ id }) => id === objective.id)
      const current = await latest()
      if (current.status !== 'approved') {
        let returned = current
        if (current.status !== 'correction_requested') {
          const submitted = await submit(current.revision)
          const review = { expected_revision: submitted.revision, decision: 'request_correction', observation: 'Distinguir el error máximo del promedio e indicar el instrumento de referencia.' }
          await call(founder, 'POST', `${path}/validations`, 403, { data: review })
          const decision = await call(manager, 'POST', `${path}/validations`, 201, { data: review })
          expect(decision).toMatchObject({ actor_id: reviewer.id, decision: review.decision, observation: review.observation })
          expect(decision.created_at).toBeTruthy()
          returned = await latest()
          expect(returned.status).toBe('correction_requested')
        }
        if (!activity.completed_at) {
          await call(founder, 'POST', `${tracking}/activities/${activity.id}/completion`, 200, {
            data: { expected_revision: activity.revision, completed: true },
          })
        }
        const corrected = await call(founder, 'PUT', path, 200, {
          data: {
            expected_revision: (await latest()).revision, area_id: returned.area_id, title: returned.title,
            deliverable: returned.deliverable, description: 'El mayor desvío fue de 2,4 puntos de humedad relativa; el promedio absoluto fue de 1,57. Se usó el mismo higrómetro en ambos túneles.',
          },
        })
        const pending = await submit(corrected.revision)
        await call(manager, 'POST', `${path}/validations`, 201, {
          data: { expected_revision: pending.revision, decision: 'approve', observation: 'La matriz identifica las estaciones, el error máximo y el valor de referencia.' },
        })
      }
      const schedule = await call(founder, 'GET', `${tracking}/schedule`, 200)
      expect(schedule).toEqual(expect.arrayContaining([expect.objectContaining({ id: activity.id, completed_at: expect.any(String) })]))
      await manager.getByRole('button', { name: 'Objetivos y actividades', exact: true }).click()
      await expect(manager.getByRole('button', { name: objective.title, exact: true })).toBeVisible()
      const progress = manager.getByRole('progressbar', { name: `Avance de ${objective.title}` })
      await expect.poll(() => progress.evaluate(element => Number(element.getAttribute('aria-valuenow') ?? element.value))).toBe(100)
      const finance = await call(founder, 'GET', `/cycles/${cycle.id}/finanzas/summary`, 200)
      expect(finance.currency).toBe('CRC')
    })

    if (manifestPath) {
      await test.step('Conservar expedientes de Prototipado con contexto financiero y operativo', async () => {
        for (const [cycleId, name, amount, observation] of [
          [cycle.id, 'Sensores y carcasas de estación', '480000.00', 'Tres estaciones, protectores de intemperie y repuestos de calibración.'],
          [other.cycle.id, 'Fibra recuperada y moldes prensados', '320000.00', 'Lote de doce paneles y una matriz intercambiable para la prueba de absorción.'],
        ]) {
          await call(coord, 'POST', `/cycles/${cycleId}/finanzas/items`, 201, { data: { name, amount, observation } })
        }
        const meeting = await call(manager, 'POST', `/cycles/${cycle.id}/meetings`, 201, {
          data: { title: 'Revisión de mediciones con el equipo de campo', scheduled_at: `${day(0)}T16:00:00Z`, participants: ['Equipo de instrumentación', 'Gestión de Prototipado'] },
        })
        await call(manager, 'POST', `/cycles/${cycle.id}/meetings/${meeting.id}/minutes`, 201, {
          data: { content: 'Se revisaron los desvíos de las tres estaciones. El equipo acordó repetir la medición al amanecer y comparar el tiempo de transmisión tras el rocío.' },
        })
        const draft = await call(manager, 'POST', `/cycles/${cycle.id}/reports`, 201, {
          data: { period_start: day(-7), period_end: day(1) },
        })
        expect(draft.composition.evidence.map(({ id }) => id)).toContain(evidence.id)
        manifest.record({ type: 'report-draft', id: draft.id, cycleId: cycle.id })
        for (const actor of [reviewer, owner]) {
          await call(coord, 'POST', `/entrepreneurships/${other.project.id}/assignments`, 201, {
            data: { user_id: actor.id, role: actor.role },
          })
        }
        const otherCanvas = await call(founder, 'GET', `${otherTracking}/canvas`, 200)
        const area = otherCanvas.areas.find(({ key }) => key === 'mvp')
        expect(area).toBeDefined()
        const acoustic = await call(founder, 'POST', `${otherTracking}/objectives`, 201, {
          data: {
            area_id: area.id,
            title: 'Comparar absorción acústica de paneles prensados',
            deliverable: 'Matriz comparativa de doce paneles por densidad y espesor',
            description: 'Ensayar tres densidades de fibra recuperada a 500 Hz, 1 kHz y 2 kHz frente al panel de referencia del laboratorio.',
          },
        })
        await call(founder, 'POST', `${otherTracking}/activities`, 201, {
          data: {
            title: 'Acondicionar las muestras a humedad estable durante 48 horas',
            objective_id: acoustic.id, responsible_id: owner.id, starts_on: day(1), ends_on: day(3),
          },
        })
      })
      return
    }

    await test.step('Aprobar el informe trazable y descargar el PDF del worker', async () => {
      const reports = `/cycles/${cycle.id}/reports`
      const draft = await call(manager, 'POST', reports, 201, {
        data: { period_start: day(-7), period_end: day(1) },
      })
      expect(draft.status).toBe('borrador')
      expect(draft.composition.evidence.map(({ id }) => id)).toContain(evidence.id)
      const path = `${reports}/${draft.id}`
      const approved = await call(manager, 'POST', `${path}/approval`, 200, {
        data: { expected_revision: draft.revision, observation: 'Revisión de datos ficticios QA', human_reviewed: true },
      })
      expect(approved.status).toBe('aprobado')
      expect(approved.composition).toEqual(draft.composition)
      await call(manager, 'PUT', path, 409, {
        data: { expected_revision: approved.revision, observation: 'Corrección QA', narrative: 'Cambio denegado' },
      })
      await expect.poll(async () => {
        const current = await call(manager, 'GET', path, 200)
        return Boolean(current.pdf_generated_at)
      }, { timeout: 60_000, intervals: [1000, 2500, 5000], message: 'El worker debe generar el PDF en staging' }).toBe(true)
      const access = await call(manager, 'GET', `${path}/pdf`, 200)
      const pdf = await downloadPrivate(request, access.url)
      expect(pdf.status).toBe(200)
      expect(pdf.body.subarray(0, 4).toString(), 'Firma de archivo PDF').toBe('%PDF')
    })
  } catch (error) {
    scenarioFailed = true
    throw error
  } finally {
    // Only revoke the assignments created in this run; preserve history and synthetic expedientes.
    const results = await Promise.allSettled((manifestPath ? [] : cleanup).map((revoke) => revoke()))
    await Promise.allSettled(contexts.map((context) => context.close()))
    manifest.close()
    if (results.some(({ status }) => status === 'rejected')) {
      test.info().annotations.push({ type: 'limpieza', description: 'Revisar asignaciones de los expedientes de esta corrida' })
      if (!scenarioFailed) throw new Error('No se pudieron revocar todas las asignaciones QA de esta corrida')
    }
  }
})
