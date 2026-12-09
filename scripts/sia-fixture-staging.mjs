import { appendFileSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { chromium, loginStaging } from './sia-test-browser.mjs'

const home = homedir()
const config = join(process.env.XDG_CONFIG_HOME ?? join(home, '.config'), 'sia')
const manifest = join(config, 'fixtures-prototipado-2026-12-09.jsonl')

function inventory() {
  const stat = statSync(manifest)
  if (!stat.isFile() || (stat.mode & 0o077) || stat.uid !== process.getuid()) {
    throw new Error('El inventario de staging debe ser privado y pertenecer al operador.')
  }
  const entries = readFileSync(manifest, 'utf8').trim().split('\n').map(line => JSON.parse(line))
  if (entries.some(entry => entry.environment !== 'staging' || entry.synthetic !== true)) {
    throw new Error('Inventario ajeno a staging.')
  }
  return entries
}

function record(item) {
  appendFileSync(manifest, `${JSON.stringify({ environment: 'staging', synthetic: true, ...item })}\n`)
}

async function request(page, method, path, status, options = {}) {
  const result = await page.request.fetch(`/api/sia${path}`, { method, maxRedirects: 0, ...options })
  if (result.status() !== status) {
    throw new Error(`${method} ${path}: HTTP ${result.status()} (esperado ${status})`)
  }
  if (status !== 204 && status < 400) return result.json()
}

const day = offset => new Date(Date.now() + offset * 86400000).toISOString().slice(0, 10)

async function seedNacar(coordinator, manager, founder) {
  const name = 'Nácar Costero'
  const entries = inventory()
  let project = entries.find(entry => entry.type === 'project' && entry.name === name)
  let cycle = entries.find(entry => entry.type === 'cycle' && entry.projectId === project?.id)
  if (!project) {
    const created = await request(coordinator.page, 'POST', '/entrepreneurships', 201, { data: { name } })
    project = { type: 'project', id: created.id, name }
    record(project)
  }
  const projectsPath = `/entrepreneurships/${project.id}`
  const verified = await request(coordinator.page, 'GET', projectsPath, 200)
  if (verified.name !== name) throw new Error('El UUID no corresponde al expediente esperado.')
  if (!cycle) {
    const enrollments = await request(coordinator.page, 'GET', `${projectsPath}/enrollments`, 200)
    const enrollment = enrollments.find(item => item.program === 'Prototipado') ??
      await request(coordinator.page, 'POST', `${projectsPath}/enrollments`, 201, {
        data: { program: 'Prototipado', enrolled_at: new Date().toISOString() },
      })
    const title = 'Cultivo piloto de almácigos en bandejas compostables'
    const created = await request(coordinator.page, 'POST', `/entrepreneurships/enrollments/${enrollment.id}/cycles`, 201, {
      data: { name: title },
    })
    cycle = { type: 'cycle', id: created.id, projectId: project.id, enrollmentId: enrollment.id }
    record(cycle)
  }
  const prefix = `/cycles/${cycle.id}`
  const tracking = `${prefix}/seguimiento`
  const team = await request(coordinator.page, 'GET', `${projectsPath}/assignments`, 200)
  if (!team.some(item => item.role === 'Emprendedor' && item.email === founder.user.email)) {
    await request(founder.page, 'GET', `${tracking}/canvas`, 403)
  }
  for (const actor of [manager, founder]) {
    if (team.some(item => item.role === actor.user.role && item.email === actor.user.email)) continue
    await request(coordinator.page, 'POST', `${projectsPath}/assignments`, 201, {
      data: { user_id: actor.user.id, role: actor.user.role },
    })
  }

  const canvas = await request(founder.page, 'GET', `${tracking}/canvas`, 200)
  const area = canvas.areas.find(item => item.key === 'mvp')
  if (!area) throw new Error('Canvas de Prototipado sin área MVP.')
  const title = 'Comprobar la resistencia húmeda de las bandejas de fibra'
  const objectives = await request(founder.page, 'GET', `${tracking}/objectives`, 200)
  const objective = objectives.find(item => item.title === title) ??
    await request(founder.page, 'POST', `${tracking}/objectives`, 201, {
      data: {
        title, area_id: area.id,
        deliverable: 'Ficha de resistencia por lote para el piloto de almácigos',
        description: 'Comparar dos mezclas de bagazo y cascarilla con riego diario. Medir integridad por celda y pérdida de masa al día siete.',
      },
    })
  const activities = await request(founder.page, 'GET', `${tracking}/activities`, 200)
  for (const [name, start, end, completed] of [
    ['Medir la carga al colapso tras 24 horas de riego', -6, -2, true],
    ['Registrar pérdida de masa y desmolde al día siete', -1, 4, false],
  ]) {
    const item = activities.find(activity => activity.title === name && activity.objective_id === objective.id) ??
      await request(founder.page, 'POST', `${tracking}/activities`, 201, {
        data: {
          title: name, objective_id: objective.id, responsible_id: founder.user.id,
          starts_on: day(start), ends_on: day(end),
        },
      })
    if (completed && !item.completed_at) {
      await request(founder.page, 'POST', `${tracking}/activities/${item.id}/completion`, 200, {
        data: { expected_revision: item.revision, completed: true },
      })
    }
  }
  const current = (await request(founder.page, 'GET', `${tracking}/objectives`, 200))
    .find(item => item.id === objective.id)
  if (current.status === 'draft') {
    await request(founder.page, 'POST', `${tracking}/objectives/${objective.id}/submit`, 200, {
      data: { expected_revision: current.revision },
    })
  }
  const pending = (await request(manager.page, 'GET', `${tracking}/objectives`, 200))
    .find(item => item.id === objective.id)
  if (pending.status === 'pending_validation') {
    await request(manager.page, 'POST', `${tracking}/objectives/${objective.id}/validations`, 201, {
      data: { expected_revision: pending.revision, decision: 'approve', observation: 'Se comprobó el ensayo inicial. Mantener pendiente la desintegración al día siete.' },
    })
  }
  const budget = await request(coordinator.page, 'GET', `${prefix}/finanzas/summary`, 200)
  if (!budget.items.some(item => item.name === 'Matrices y fibras del lote piloto')) {
    await request(coordinator.page, 'POST', `${prefix}/finanzas/items`, 201, {
      data: { name: 'Matrices y fibras del lote piloto', amount: '365000.00', observation: 'Matriz de cuatro celdas, 12 kg de fibra y calibración de carga.' },
    })
  }
  const summary = await request(founder.page, 'GET', `${tracking}/summary`, 200)
  if (Number(summary.progress_percent) !== 50) throw new Error('El progreso calculado de Nácar no es 50 %.')
  console.log('Nácar Costero · dos actividades, una completada · 50 % · presupuesto ₡365 000')
}

async function reviewBrumaPurchase(manager, founder) {
  const entries = inventory()
  const project = entries.find(entry => entry.type === 'project' && entry.name === 'Bruma Sensorial')
  const cycle = entries.find(entry => entry.type === 'cycle' && entry.projectId === project?.id)
  if (!cycle) throw new Error('Falta Bruma Sensorial en el inventario.')
  const purchases = `/cycles/${cycle.id}/finanzas/purchases`
  const matching = (await request(founder.page, 'GET', purchases, 200))
    .filter(item => item.supplier === 'Taller Calima Instrumentación' && item.created_by === founder.user.id)
  if (matching.length !== 1) throw new Error('No hay un único trámite sintético de Bruma.')
  let [item] = matching
  const url = `${purchases}/${item.id}/transitions`
  const transition = (page, action, status, observation) =>
    request(page, 'POST', url, status, { data: { action, expected_revision: item.revision, observation } })
  if (item.status === 'draft') {
    item = await transition(founder.page, 'submit', 200, 'Solicitud de revisión para las carcasas y fijaciones de campo.')
  }
  if (item.status === 'submitted') {
    await transition(founder.page, 'request_correction', 403, 'La cuenta solicitante no puede revisar su propio trámite.')
    item = await transition(manager.page, 'request_correction', 200, 'Desglosar la protección de intemperie y las horas de instalación antes de conciliar la cotización.')
  }
  if (item.status === 'correction_requested') {
    item = await request(founder.page, 'PUT', `${purchases}/${item.id}`, 200, { data: {
      expected_revision: item.revision, item_id: item.item_id, kind: item.kind, amount: item.amount,
      supplier: item.supplier, invoice_number: 'BR-2609-014', submission_date: day(0),
      description: '₡82 000 en carcasas estancas y fijaciones; ₡43 000 en instalación y prueba de continuidad.',
      checklist: Object.fromEntries(Object.keys(item.checklist).map(key => [key, true])),
      observation: 'Desglose agregado al trámite ficticio para el ejercicio de validación.',
    } })
    item = await transition(founder.page, 'submit', 200, 'Se adjunta el desglose de piezas y mano de obra dentro de la simulación.')
    item = await request(manager.page, 'POST', url, 200, { data: {
      action: 'validate', expected_revision: item.revision, human_reviewed: true,
      observation: 'Validación simulada del checklist ficticio; no implica aprobación de pago ni registro externo.',
    } })
  }
  if (item.status !== 'validated') throw new Error('No se confirmó la validación del trámite sintético.')
  console.log('Bruma Sensorial · compra devuelta, corregida y validada en staging · sin trámite externo ni pago')
}

async function verifyNacarReport(manager, founder) {
  const entries = inventory()
  const project = entries.find(entry => entry.type === 'project' && entry.name === 'Nácar Costero')
  const cycle = entries.find(entry => entry.type === 'cycle' && entry.projectId === project?.id)
  if (!cycle) throw new Error('Falta el ciclo de Nácar en el inventario.')
  const prefix = `/cycles/${cycle.id}`
  const tracking = `${prefix}/seguimiento`
  const activity = (await request(founder.page, 'GET', `${tracking}/activities`, 200))
    .find(item => item.title === 'Medir la carga al colapso tras 24 horas de riego')
  const evidenceTitle = 'Carga máxima y deformación después del primer riego'
  let evidence = (await request(founder.page, 'GET', `${tracking}/evidence`, 200))
    .find(item => item.activity_id === activity.id && item.title === evidenceTitle)
  if (!evidence) {
    const document = await request(founder.page, 'POST', `/entrepreneurships/${project.id}/documents`, 201, {
      multipart: { file: {
        name: 'nacar-ensayo-resistencia.csv', mimeType: 'text/csv',
        buffer: Buffer.from('muestra,mezcla,carga_maxima_n,deformacion_mm\nNC-A01,bagazo-65,28.2,3.1\nNC-B01,bagazo-75,31.5,2.7\n'),
      } },
    })
    evidence = await request(founder.page, 'POST', `${tracking}/evidence`, 201, { data: {
      title: evidenceTitle, activity_id: activity.id, kind: 'file', document_id: document.id,
    } })
  }
  const target = (await request(manager.page, 'GET', `${tracking}/objectives`, 200))
    .find(item => item.id === activity.objective_id)
  if (target.status === 'pending_validation') {
    await request(manager.page, 'POST', `${tracking}/objectives/${target.id}/validations`, 201, {
      data: { expected_revision: target.revision, decision: 'approve', observation: 'Se conserva la comparación de dos mezclas; la prueba de degradación continúa pendiente.' },
    })
  }
  const meetings = await request(manager.page, 'GET', `${prefix}/meetings`, 200)
  const title = 'Mesa de materiales y resistencia al riego'
  const meeting = meetings.find(item => item.title === title) ?? await request(manager.page, 'POST', `${prefix}/meetings`, 201, {
    data: { title, scheduled_at: `${day(0)}T16:00:00Z`, participants: ['Equipo de formulación', 'Gestión de Prototipado'] },
  })
  const minutes = await request(manager.page, 'GET', `${prefix}/meetings/${meeting.id}/minutes`, 200)
  if (!minutes.length) {
    await request(manager.page, 'POST', `${prefix}/meetings/${meeting.id}/minutes`, 201, {
      data: { content: 'La mezcla de 75 % de bagazo resistió 31,5 N. Se acordó repetir el ensayo con seis muestras y medir pérdida de masa al día siete.' },
    })
  }
  const reports = `${prefix}/reports`
  const existing = entries.find(item => item.type === 'report-approved' && item.cycleId === cycle.id)
  let report = existing ? await request(manager.page, 'GET', `${reports}/${existing.id}`, 200)
    : (await request(manager.page, 'GET', reports, 200)).find(item => item.kind === 'avance-piloto')
  if (!report) {
    report = await request(manager.page, 'POST', reports, 201, {
      data: {
        kind: 'avance-piloto', period_start: day(-7), period_end: day(1),
        narrative: 'El primer ensayo identificó una diferencia de 3,3 N entre las dos mezclas. Se mantiene pendiente la evaluación de masa tras siete días. Fuente: matriz de resistencia del primer riego.',
      },
    })
  }
  if (!report.composition.evidence.some(item => item.id === evidence.id)) {
    throw new Error('La fuente sintética no está incluida en el informe.')
  }
  const reportPath = `${reports}/${report.id}`
  if (report.status === 'borrador') {
    await request(founder.page, 'POST', `${reportPath}/approval`, 403, {
      data: { expected_revision: report.revision, human_reviewed: true, observation: 'Control de permisos del caso sintético.' },
    })
    report = await request(manager.page, 'POST', `${reportPath}/approval`, 200, {
      data: { expected_revision: report.revision, human_reviewed: true, observation: 'Aprobación simulada para comprobar el worker; no es un informe institucional.' },
    })
  }
  for (let attempt = 0; attempt < 30 && !report.pdf_generated_at; attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 2000))
    report = await request(manager.page, 'GET', reportPath, 200)
  }
  if (!report.pdf_generated_at) throw new Error('El worker no generó el PDF de Nácar.')
  const access = await request(manager.page, 'GET', `${reportPath}/pdf`, 200)
  const signed = new URL(access.url)
  if (signed.protocol !== 'https:' || !access.expires_in) throw new Error('Falta firma temporal del PDF.')
  const bare = new URL(signed)
  bare.search = ''
  const unsigned = await manager.page.request.get(bare.href, { maxRedirects: 0 })
  if (unsigned.ok()) throw new Error('El objeto de Garage no es privado.')
  const download = await manager.page.request.get(signed.href, { maxRedirects: 0 })
  const content = await download.body()
  if (!download.ok() || content.subarray(0, 4).toString() !== '%PDF') throw new Error('El PDF no se pudo descargar.')
  const destination = join(process.env.XDG_DATA_HOME ?? join(home, '.local/share'), 'sia', 'verified-pdf')
  mkdirSync(destination, { recursive: true, mode: 0o700 })
  writeFileSync(join(destination, 'nacar-costero.pdf'), content, { mode: 0o600 })
  if (!existing) record({ type: 'report-approved', id: report.id, cycleId: cycle.id })
  console.log(`Nácar Costero · PDF real del worker (${content.length} bytes) · firma y permisos verificados`)
}

const browser = await chromium.launch()
try {
  const [coordinator, manager, founder] = await Promise.all([
    loginStaging(browser, 'Coordinadora'),
    loginStaging(browser, 'Gestor'),
    loginStaging(browser, 'Emprendedor'),
  ])
  await seedNacar(coordinator, manager, founder)
  await reviewBrumaPurchase(manager, founder)
  await verifyNacarReport(manager, founder)
} finally {
  await browser.close()
}
