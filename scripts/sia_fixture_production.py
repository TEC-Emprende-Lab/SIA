"""Populate only the explicitly inventoried SIA production rehearsal projects."""

import base64
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

from sia_browser import ORIGINS, browser


CASES = (
    {
        "name": "Bruma Sensorial", "cycle": "Validación en túneles de cultivo",
        "goal": "Calibrar la estación de humedad para viveros", "deliverable": "Protocolo y matriz de calibración",
        "narrative": "El mayor desvío observado fue de 2,4 puntos de humedad relativa. Se acordó repetir la lectura al amanecer y registrar la deriva nocturna.",
        "tasks": ("Comparar las estaciones con el higrómetro de referencia", "Medir deriva nocturna tres días"),
        "done": 2, "budget": "480000.00", "item": "Sensores, fijaciones y calibración",
        "supplier": "Taller Calima Instrumentación", "cost": "125000.00",
        "csv": "estacion,tunel,referencia_hr,lectura_hr\nBS-01,Norte,72.4,74.0\nBS-02,Sur,76.1,78.5\n",
    },
    {
        "name": "ReVeta Circular", "cycle": "Paneles de fibra para interiores",
        "goal": "Comparar la absorción acústica de los paneles prensados", "deliverable": "Ficha de absorción por densidad",
        "narrative": "Se acondicionaron doce placas. Los cuatro prototipos de densidad media se medirán primero a 500 Hz y 1 kHz.",
        "tasks": ("Acondicionar las placas durante 48 horas", "Medir absorción y varianza del lote"),
        "done": 1, "budget": "320000.00", "item": "Fibra recuperada y matrices prensadas",
        "supplier": "Materiales Bosque de Fibra", "cost": "84000.00",
        "csv": "placa,espesor_mm,densidad_kg_m3\nRV-01,22,148\nRV-02,22,154\n",
    },
    {
        "name": "Nácar Costero", "cycle": "Bandejas compostables para almácigos",
        "goal": "Comprobar la resistencia de las bandejas al riego", "deliverable": "Ficha de resistencia y degradación por lote",
        "narrative": "Se preparó el protocolo para dos mezclas de bagazo. Falta la primera medición con riego diario y la pérdida de masa al día siete.",
        "tasks": ("Medir carga hasta el colapso después del primer riego", "Verificar pérdida de masa al día siete"),
        "done": 0, "budget": "365000.00", "item": "Matrices y fibras del lote piloto",
        "supplier": "Moldes Alba del Pacífico", "cost": "107500.00",
        "csv": "muestra,mezcla,celda,estado\nNC-A01,bagazo-65,4,acondicionamiento\nNC-B01,bagazo-75,4,acondicionamiento\n",
    },
)


def day(offset):
    return (datetime.now(UTC) + timedelta(days=offset)).date().isoformat()


def app(evaluate, method, path, expected, *, body=None, attachment=None):
    arguments = json.dumps({
        "origin": ORIGINS["production"], "method": method, "path": "/api/sia" + path,
        "data": body, "attachment": attachment,
    })
    output = evaluate(f"""async () => {{
        const input = {arguments};
        if (location.origin !== input.origin) return 'SIA_FIXTURE_WRONG_ORIGIN';
        const options = {{ method: input.method, redirect: 'error' }};
        if (input.attachment) {{
            const form = new FormData();
            form.append('file', new File([input.attachment.content], input.attachment.name, {{ type: 'text/csv' }}));
            options.body = form;
        }} else if (input.data !== null) {{
            options.headers = {{ 'Content-Type': 'application/json' }};
            options.body = JSON.stringify(input.data);
        }}
        const response = await fetch(input.path, options);
        const value = response.ok ? await response.json() : null;
        const bytes = new TextEncoder().encode(JSON.stringify([response.status, value]));
        let binary = '';
        for (const byte of bytes) binary += String.fromCharCode(byte);
        return 'SIA_FIXTURE:' + btoa(binary);
    }}""")
    match = re.search(r"SIA_FIXTURE:([A-Za-z0-9+/=]+)", output)
    if not match:
        raise RuntimeError(f"Sin respuesta del navegador: {method} {path}")
    status, data = json.loads(base64.b64decode(match[1]))
    if status != expected:
        raise RuntimeError(f"{method} {path}: HTTP {status}, esperado {expected}")
    return data


def seed(call, case, entries, record):
    name = case["name"]
    project = next((row for row in entries if row["type"] == "project" and row["name"] == name), None)
    if project is None:
        existing = call("GET", "/entrepreneurships?limit=100&offset=0", 200)
        if len(existing) >= 100 or any(row["name"] == name for row in existing):
            raise RuntimeError(f"No se puede acreditar que el nombre {name} esté libre en producción.")
        created = call("POST", "/entrepreneurships", 201, body={"name": name})
        project = record(type="project", id=created["id"], name=name)
    path = f"/entrepreneurships/{project['id']}"
    if call("GET", path, 200)["name"] != name:
        raise RuntimeError("El manifiesto no corresponde al expediente esperado.")

    cycle = next((row for row in entries if row["type"] == "cycle" and row["projectId"] == project["id"]), None)
    if cycle is None:
        enrollments = call("GET", path + "/enrollments", 200)
        enrollment = next((item for item in enrollments if item["program"] == "Prototipado"), None)
        if enrollment is None:
            enrollment = call("POST", path + "/enrollments", 201, body={
                "program": "Prototipado", "enrolled_at": datetime.now(UTC).isoformat(),
            })
        course = f"/entrepreneurships/enrollments/{enrollment['id']}/cycles"
        cycles = call("GET", course, 200)
        created = next((item for item in cycles if item["name"] == case["cycle"]), None)
        if created is None:
            created = call("POST", course, 201, body={"name": case["cycle"]})
        cycle = record(type="cycle", id=created["id"], projectId=project["id"], enrollmentId=enrollment["id"])
    prefix = f"/cycles/{cycle['id']}"
    tracking = prefix + "/seguimiento"
    canvas = call("GET", tracking + "/canvas", 200)
    area = next(row for row in canvas["areas"] if row["key"] == "mvp")
    objectives = call("GET", tracking + "/objectives", 200)
    objective = next((item for item in objectives if item["title"] == case["goal"]), None)
    if objective is None:
        objective = call("POST", tracking + "/objectives", 201, body={
            "title": case["goal"], "area_id": area["id"], "deliverable": case["deliverable"],
            "description": case["narrative"],
        })
    responsible = call("GET", "/me", 200)["id"]
    tasks = call("GET", tracking + "/activities", 200)
    activity_ids = []
    for index, title in enumerate(case["tasks"]):
        task = next((item for item in tasks if item["title"] == title and item["objective_id"] == objective["id"]), None)
        if task is None:
            task = call("POST", tracking + "/activities", 201, body={
                "title": title, "objective_id": objective["id"], "responsible_id": responsible,
                "starts_on": day(-6 + index), "ends_on": day(-2 if index < case["done"] else 4),
            })
        if not task["completed_at"] and index < case["done"]:
            call("POST", f"{tracking}/activities/{task['id']}/completion", 200, body={
                "expected_revision": task["revision"], "completed": True,
            })
        activity_ids.append(task["id"])

    evidence_title = f"Registro de mediciones · {name}"
    evidence = call("GET", tracking + "/evidence", 200)
    if not any(item["title"] == evidence_title for item in evidence):
        document = call("POST", path + "/documents", 201, attachment={
            "name": f"{name.lower().replace(' ', '-')}-mediciones.csv", "content": case["csv"],
        })
        record(type="document", id=document["id"], projectId=project["id"])
        call("POST", tracking + "/evidence", 201, body={
            "title": evidence_title, "activity_id": activity_ids[0], "kind": "file", "document_id": document["id"],
        })
    objective = next(item for item in call("GET", tracking + "/objectives", 200) if item["id"] == objective["id"])
    goal = f"{tracking}/objectives/{objective['id']}"
    if case["done"] and objective["status"] == "draft":
        objective = call("POST", goal + "/submit", 200, body={"expected_revision": objective["revision"]})
    if case["done"] and objective["status"] == "pending_validation":
        call("POST", goal + "/validations", 201, body={
            "expected_revision": objective["revision"], "decision": "approve",
            "observation": "La revisión del caso sintético confirma las mediciones adjuntas y mantiene abiertos los pasos pendientes.",
        })

    meetings = call("GET", prefix + "/meetings", 200)
    title = f"Revisión técnica de campo · {name}"
    meeting = next((item for item in meetings if item["title"] == title), None)
    if meeting is None:
        meeting = call("POST", prefix + "/meetings", 201, body={
            "title": title, "scheduled_at": day(0) + "T16:00:00Z",
            "participants": ["Equipo de prototipo", "Gestión de Prototipado"],
        })
    minutes = f"{prefix}/meetings/{meeting['id']}/minutes"
    if not call("GET", minutes, 200):
        call("POST", minutes, 201, body={"content": case["narrative"]})

    finance = prefix + "/finanzas"
    summary = call("GET", finance + "/summary", 200)
    item = next((item for item in summary["items"] if item["name"] == case["item"]), None)
    if item is None:
        item = call("POST", finance + "/items", 201, body={
            "name": case["item"], "amount": case["budget"], "observation": case["deliverable"],
        })
    call("POST", finance + "/purchases", 201, body={
        "item_id": item["id"], "kind": "factura", "amount": case["cost"], "supplier": case["supplier"],
        "description": case["item"], "request_key": f"fixture:{cycle['id']}:insumos",
    })
    progress = call("GET", tracking + "/summary", 200)["progress_percent"]
    if float(progress) != case["done"] * 50:
        raise RuntimeError(f"Avance inesperado para {name}.")
    print(f"{name}: avance {progress} %, reunión, evidencia privada y compra en borrador.", flush=True)
    return prefix


def verify_report(call, prefix, record, destination):
    reports = prefix + "/reports"
    report = next((item for item in call("GET", reports, 200) if item["kind"] == "avance-piloto"), None)
    if report is None:
        report = call("POST", reports, 201, body={
            "kind": "avance-piloto", "period_start": day(-7), "period_end": day(1),
            "narrative": CASES[0]["narrative"],
        })
    if not report["composition"]["evidence"] or not report["composition"]["objectives"]:
        raise RuntimeError("Informe sin evidencia u objetivos trazables.")
    path = f"{reports}/{report['id']}"
    if report["status"] == "borrador":
        report = call("POST", path + "/approval", 200, body={
            "expected_revision": report["revision"], "human_reviewed": True,
            "observation": "Simulación autorizada con expediente ficticio; no es una aprobación institucional.",
        })
    record(type="report-approved", id=report["id"], cycleId=report["cycle_id"])
    for _ in range(30):
        if report["pdf_generated_at"]:
            break
        time.sleep(2)
        report = call("GET", path, 200)
    if not report["pdf_generated_at"]:
        raise RuntimeError("El worker de producción no generó el PDF.")
    access = call("GET", path + "/pdf", 200)
    signed = urlsplit(access["url"])
    if signed.scheme != "https" or not access["expires_in"]:
        raise RuntimeError("El PDF no tiene la firma HTTPS esperada.")
    try:
        with urlopen(urlunsplit(signed._replace(query="")), timeout=8):
            raise RuntimeError("El objeto de Garage permite lectura sin firma.")
    except HTTPError as error:
        if error.code not in {401, 403}:
            raise RuntimeError(f"Acceso no firmado: HTTP {error.code}.") from None
    try:
        with urlopen(access["url"], timeout=8) as response:
            data = response.read(2_000_000)
    except OSError:
        raise RuntimeError("No se pudo descargar el PDF con firma.") from None
    if not data.startswith(b"%PDF"):
        raise RuntimeError("El contenido descargado no es un PDF.")
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    (destination / "bruma-sensorial-production.pdf").write_bytes(data)
    print(f"Bruma Sensorial: PDF del worker de producción; {len(data)} bytes; acceso sin firma denegado.")


def main():
    if os.environ.get("SIA_CONFIRM_PRODUCTION_FIXTURES") != "1":
        raise SystemExit("La carga productiva requiere SIA_CONFIRM_PRODUCTION_FIXTURES=1.")
    os.umask(0o077)
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "sia"
    destination = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "sia" / "verified-pdf"
    manifest = config / "fixtures-production-prototipado-2026-12-09.jsonl"
    fd = os.open(manifest, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as handle:
        import fcntl

        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stat = os.fstat(handle.fileno())
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise RuntimeError("El inventario debe pertenecer al operador y ser privado.")
        entries = [json.loads(line) for line in handle if line.strip()]
        if any(item["environment"] != "production" or item["synthetic"] is not True for item in entries):
            raise RuntimeError("El inventario contiene registros ajenos al ensayo de producción.")

        def record(**fields):
            line = {"environment": "production", "synthetic": True, **fields}
            if line not in entries:
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
                entries.append(line)
            return line

        with browser("production") as evaluate:
            def call(*args, **kwargs):
                return app(evaluate, *args, **kwargs)

            if call("GET", "/me", 200)["role"] != "Coordinadora":
                raise RuntimeError("Se requiere la compañía de una sesión institucional Coordinadora.")
            # Refuse data writes until the production API and Web expose the team query.
            probe = evaluate("""async () => {
                const r = await fetch('/api/sia/entrepreneurships/00000000-0000-0000-0000-000000000000/assignments');
                return 'TEAM_ROUTE:' + r.status + ':' + ((await r.json()).detail ?? '');
            }""")
            if "TEAM_ROUTE:404:" not in probe or "Not Found" in probe:
                raise RuntimeError("El endpoint de Equipo de producción aún no está validado.")
            prefixes = [seed(call, case, entries, record) for case in CASES]
            verify_report(call, prefixes[0], record, destination)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
