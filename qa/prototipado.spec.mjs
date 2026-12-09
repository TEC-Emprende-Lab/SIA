import { randomUUID } from 'node:crypto'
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

async function newCycle(page, name) {
  const project = await call(page, 'POST', '/entrepreneurships', 201, { data: { name } })
  const enrollment = await call(page, 'POST', `/entrepreneurships/${project.id}/enrollments`, 201, {
    data: { program: 'Prototipado', enrolled_at: new Date().toISOString() },
  })
  const cycle = await call(page, 'POST', `/entrepreneurships/enrollments/${enrollment.id}/cycles`, 201, {
    data: { name },
  })
  return { project, enrollment, cycle }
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
    const name = `[QA] Prototipado ${randomUUID().slice(0, 12)}`
    const { project, enrollment, cycle } = await newCycle(coord, name)
    const other = await newCycle(coord, `${name} · sin asignar`)
    const team = `/entrepreneurships/${project.id}/assignments`
    for (const actor of [reviewer, owner]) {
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
      await expect(manager.getByRole('heading', { name, exact: true })).toBeVisible()
    })

    const { objective, activity, evidence } = await test.step('Registrar avance y descargar evidencia privada', async () => {
      const canvas = await call(founder, 'GET', `${tracking}/canvas`, 200)
      const area = canvas.areas.find(({ key }) => key === 'mvp')
      expect(area, 'Área de producto mínimo viable').toBeDefined()
      const objective = await call(founder, 'POST', `${tracking}/objectives`, 201, {
        data: { title: 'Validar prototipo sintético', area_id: area.id, deliverable: 'Registro QA' },
      })
      const activity = await call(founder, 'POST', `${tracking}/activities`, 201, {
        data: {
          title: 'Prueba del entregable', objective_id: objective.id, responsible_id: owner.id,
          starts_on: day(-7), ends_on: day(-1),
        },
      })
      const file = Buffer.from('Evidencia sintética de SIA QA.\n')
      const doc = await call(founder, 'POST', `/entrepreneurships/${project.id}/documents`, 201, {
        multipart: { file: { name: 'evidencia-qa.txt', mimeType: 'text/plain', buffer: file } },
      })
      const evidence = await call(founder, 'POST', `${tracking}/evidence`, 201, {
        data: { title: 'Evidencia sintética QA', activity_id: activity.id, kind: 'file', document_id: doc.id },
      })
      expect(evidence.document_id).toBe(doc.id)
      const access = await call(manager, 'GET', `/entrepreneurships/${project.id}/documents/${doc.id}/access`, 200)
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
      const submitted = await submit(objective.revision)
      const review = { expected_revision: submitted.revision, decision: 'request_correction', observation: 'Ampliar el resultado de la prueba QA' }
      await call(founder, 'POST', `${path}/validations`, 403, { data: review })
      const decision = await call(manager, 'POST', `${path}/validations`, 201, { data: review })
      expect(decision).toMatchObject({ actor_id: reviewer.id, decision: review.decision, observation: review.observation })
      expect(decision.created_at).toBeTruthy()
      const objectives = await call(founder, 'GET', `${tracking}/objectives`, 200)
      const returned = objectives.find(({ id }) => id === objective.id)
      expect(returned.status).toBe('correction_requested')
      await call(founder, 'POST', `${tracking}/activities/${activity.id}/completion`, 200, {
        data: { expected_revision: activity.revision, completed: true },
      })
      const latest = (await call(founder, 'GET', `${tracking}/objectives`, 200)).find(({ id }) => id === objective.id)
      const corrected = await call(founder, 'PUT', path, 200, {
        data: {
          expected_revision: latest.revision, area_id: returned.area_id, title: returned.title,
          deliverable: returned.deliverable, description: 'Detalle de la corrección sintética.',
        },
      })
      const pending = await submit(corrected.revision)
      await call(manager, 'POST', `${path}/validations`, 201, {
        data: { expected_revision: pending.revision, decision: 'approve', observation: 'Corrección QA verificada' },
      })
      const schedule = await call(founder, 'GET', `${tracking}/schedule`, 200)
      expect(schedule).toEqual(expect.arrayContaining([expect.objectContaining({ id: activity.id, completed_at: expect.any(String) })]))
      await manager.getByRole('tab', { name: 'Objetivos y actividades' }).click()
      await expect(manager.getByRole('heading', { name: objective.title, exact: true })).toBeVisible()
      await expect(manager.getByRole('progressbar', { name: `Avance de ${objective.title}` })).toHaveAttribute('value', '100')
      const finance = await call(founder, 'GET', `/cycles/${cycle.id}/finanzas/summary`, 200)
      expect(finance.currency).toBe('CRC')
    })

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
    const results = await Promise.allSettled(cleanup.map((revoke) => revoke()))
    await Promise.allSettled(contexts.map((context) => context.close()))
    if (results.some(({ status }) => status === 'rejected')) {
      test.info().annotations.push({ type: 'limpieza', description: 'Revisar asignaciones de los expedientes [QA] de esta corrida' })
      if (!scenarioFailed) throw new Error('No se pudieron revocar todas las asignaciones QA de esta corrida')
    }
  }
})
