"""Verify the three SIA production roles against inventoried synthetic fixtures."""

import fcntl
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from playwright.sync_api import Error, sync_playwright
from sia_browser import browser as institutional_browser
from sia_fixture_production import app
from sia_role_production import ROLES, browser_executable, credential, open_role, verify_identity


def inventory_file():
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "sia"
    return config / "fixtures-production-prototipado-2026-12-09.jsonl"


def load_inventory():
    with os.fdopen(os.open(inventory_file(), os.O_RDONLY | os.O_NOFOLLOW), "r", encoding="utf-8") as source:
        stat = os.fstat(source.fileno())
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise RuntimeError("El inventario debe ser privado y pertenecer al operador.")
        rows = [json.loads(line) for line in source if line.strip()]
    for row in rows:
        if row["environment"] != "production" or row["synthetic"] is not True:
            raise RuntimeError("El inventario no corresponde a fixtures de producción.")
        if str(UUID(row["id"])) != row["id"]:
            raise RuntimeError("UUID de fixture no canónico.")
    return rows


def record_identities(pages):
    flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW
    with os.fdopen(os.open(inventory_file(), flags), "r+", encoding="utf-8") as sink:
        fcntl.flock(sink, fcntl.LOCK_EX)
        stat = os.fstat(sink.fileno())
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise RuntimeError("El inventario debe ser privado y pertenecer al operador.")
        existing = {json.loads(line)["id"] for line in sink if line.strip()}
        for role, (_, user) in pages.items():
            if user["id"] not in existing:
                record = {
                    "environment": "production", "synthetic": True, "type": "identity",
                    "id": str(UUID(user["id"])), "role": role,
                }
                sink.write(json.dumps(record) + "\n")
        sink.flush()
        os.fsync(sink.fileno())


def checked(page, method, path, expected, **options):
    response = page.request.fetch("/api/sia" + path, method=method, max_redirects=0, **options)
    if response.status != expected:
        raise RuntimeError(f"{method} {path}: HTTP {response.status}; esperado {expected}.")
    if response.ok:
        return response.json()


def exercise_prototyping(pages, cycle_path):
    manager, _ = pages["Gestor"]
    founder, user = pages["Emprendedor"]
    tracking = cycle_path + "/seguimiento"
    objectives = checked(founder, "GET", tracking + "/objectives", 200)
    title = "Confirmar el registro nocturno en el túnel norte"
    goal = next((item for item in objectives if item["title"] == title), None)
    if goal is None:
        canvas = checked(founder, "GET", tracking + "/canvas", 200)
        area = next(item for item in canvas["areas"] if item["key"] == "mvp")
        goal = checked(founder, "POST", tracking + "/objectives", 201, data={
            "area_id": area["id"], "title": title, "deliverable": "Lecturas nocturnas y continuidad",
            "description": "Registrar detección y precisión de la estación norte entre 19:00 y 05:00.",
        })
    activities = checked(founder, "GET", tracking + "/activities", 200)
    task = next((item for item in activities if item["objective_id"] == goal["id"]), None)
    if task is None:
        now = datetime.now(UTC).date()
        task = checked(founder, "POST", tracking + "/activities", 201, data={
            "title": "Tomar lecturas con y sin rocío", "objective_id": goal["id"],
            "responsible_id": user["id"], "starts_on": str(now - timedelta(days=2)), "ends_on": str(now),
        })
    if goal["status"] != "approved":
        goal_path = f"{tracking}/objectives/{goal['id']}"

        def current():
            return next(item for item in checked(founder, "GET", tracking + "/objectives", 200) if item["id"] == goal["id"])

        goal = current()
        if goal["status"] == "draft":
            goal = checked(founder, "POST", goal_path + "/submit", 200, data={"expected_revision": goal["revision"]})
        if goal["status"] == "pending_validation" and not task["completed_at"]:
            review = {
                "expected_revision": goal["revision"], "decision": "request_correction",
                "observation": "Separar el error de registro de los cortes de transmisión por rocío.",
            }
            checked(founder, "POST", goal_path + "/validations", 403, data=review)
            checked(manager, "POST", goal_path + "/validations", 201, data=review)
        if not task["completed_at"]:
            checked(founder, "POST", f"{tracking}/activities/{task['id']}/completion", 200, data={
                "expected_revision": task["revision"], "completed": True,
            })
        goal = current()
        if goal["status"] == "correction_requested":
            goal = checked(founder, "PUT", goal_path, 200, data={
                "expected_revision": goal["revision"], "title": goal["title"], "area_id": goal["area_id"],
                "deliverable": goal["deliverable"],
                "description": "Se conservó la bitácora del ejercicio; la precisión se registra aparte de los cortes de transmisión.",
            })
            goal = checked(founder, "POST", goal_path + "/submit", 200, data={"expected_revision": goal["revision"]})
        if goal["status"] == "pending_validation":
            checked(manager, "POST", goal_path + "/validations", 201, data={
                "expected_revision": goal["revision"], "decision": "approve",
                "observation": "Revisión simulada de la bitácora; no representa un hito institucional.",
            })
        if current()["status"] != "approved":
            raise RuntimeError("No se verificó la aprobación del objetivo sintético.")

    finance = cycle_path + "/finanzas"
    budget = checked(founder, "GET", finance + "/summary", 200)["items"]
    supplier = "Montajes Arenal Instrumentación"
    purchase = next((item for item in checked(founder, "GET", finance + "/purchases", 200)
                     if item["supplier"] == supplier and item["created_by"] == user["id"]), None)
    if purchase is None:
        purchase = checked(founder, "POST", finance + "/purchases", 201, data={
            "item_id": budget[0]["id"], "kind": "factura", "amount": "42500.00", "supplier": supplier,
            "description": "Adaptadores y fijaciones para el registrador de humedad.",
            "request_key": f"fixture:{user['id']}:adaptadores-nocturnos",
        })
    if purchase["status"] == "draft":
        transition = f"{finance}/purchases/{purchase['id']}/transitions"
        purchase = checked(founder, "POST", transition, 200, data={
            "action": "submit", "expected_revision": purchase["revision"], "observation": "Enviar desglose de insumos de la simulación.",
        })
    if purchase["status"] == "submitted":
        transition = f"{finance}/purchases/{purchase['id']}/transitions"
        purchase = checked(manager, "POST", transition, 200, data={
            "action": "request_correction", "expected_revision": purchase["revision"],
            "observation": "Separar el costo de cada adaptador antes de procesar la compra simulada.",
        })
    if purchase["status"] != "correction_requested":
        raise RuntimeError("No se verificó la devolución de la compra sintética.")
    print("Producción · Prototipado: objetivo devuelto, corregido y aprobado; compra devuelta sin ejecutar pago.")


def run(assign, exercise=False):
    entries = load_inventory()
    lookup = {row["name"]: row for row in entries if row["type"] == "project"}
    project = lookup["Bruma Sensorial"]
    other = lookup["Nácar Costero"]

    def cycle_for(root):
        entries_for_project = [
            row for row in entries if row["type"] == "cycle" and row["projectId"] == root["id"]
        ]
        if len(entries_for_project) != 1:
            raise RuntimeError("Debe existir exactamente un ciclo inventariado para el proyecto.")
        return entries_for_project[0]

    cycle = cycle_for(project)
    other_cycle = cycle_for(other)
    report = next(row for row in entries if row["type"] == "report-approved" and row["cycleId"] == cycle["id"])
    path = f"/entrepreneurships/{project['id']}"
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(executable_path=browser_executable())
        try:
            pages = {}
            for role in ROLES:
                record = credential(role)
                if not record.get("active"):
                    raise RuntimeError(f"{role}: alta interactiva de Clerk aún pendiente.")
                page, outcome = open_role(chromium, role, record)
                if outcome != "complete":
                    raise RuntimeError(f"Clerk {role}: {outcome}")
                pages[role] = (page, verify_identity(page, role, record))

            with institutional_browser("production") as evaluate:
                coordinator = app(evaluate, "GET", "/me", 200)
                if coordinator["role"] != "Coordinadora":
                    raise RuntimeError("La sesión de Profile 8 no es Coordinadora.")
                if app(evaluate, "GET", path, 200)["name"] != project["name"]:
                    raise RuntimeError("El UUID no corresponde a Bruma Sensorial.")
                team = app(evaluate, "GET", path + "/assignments", 200)
                if exercise:
                    authorized = {coordinator["id"], *(user["id"] for _, user in pages.values())}
                    users = app(evaluate, "GET", "/users", 200)
                    if {user["id"] for user in users} != authorized:
                        raise RuntimeError("El ejercicio financiero requiere que no haya otros destinatarios en producción.")
                for role, (_, user) in pages.items():
                    if not any(item["email"].lower() == user["email"].lower() and item["role"] == role for item in team):
                        if not assign:
                            raise RuntimeError(f"Falta asignar {role} al expediente sintético inventariado.")
                        app(evaluate, "POST", path + "/assignments", 201, body={"user_id": user["id"], "role": role})
            if assign:
                record_identities(pages)

            cycle_path = f"/cycles/{cycle['id']}"
            if exercise:
                exercise_prototyping(pages, cycle_path)
            for role, (page, _) in pages.items():
                checked(page, "GET", f"/cycles/{other_cycle['id']}/seguimiento/canvas", 403)
                checked(page, "GET", cycle_path + "/seguimiento/objectives", 200)
                checked(page, "GET", cycle_path + "/seguimiento/activities", 200)
                checked(page, "GET", cycle_path + "/seguimiento/evidence", 200)
                checked(page, "GET", cycle_path + "/finanzas/summary", 200)
                checked(page, "GET", cycle_path + "/finanzas/purchases", 200)
                checked(page, "GET", cycle_path + "/meetings", 200)
                checked(page, "GET", path + "/assignments", 200 if role == "Gestor" else 403)
                access = checked(page, "GET", f"{cycle_path}/reports/{report['id']}/pdf", 200)
                if not access["expires_in"] or not access["url"].startswith("https://"):
                    raise RuntimeError("PDF sin firma temporal HTTPS.")
                response = page.request.get(access["url"], max_redirects=0)
                if not response.ok or not response.body().startswith(b"%PDF"):
                    raise RuntimeError(f"{role}: no se verificó la descarga del PDF.")
                listing = checked(page, "GET", "/entrepreneurships?limit=100", 200)
                if any(item["id"] == project["id"] for item in listing):
                    page.goto(f"/expediente/{project['id']}/inscripciones/{cycle['enrollmentId']}/ciclos/{cycle['id']}")
                    page.get_by_role("button", name="Bruma Sensorial", exact=False).first.wait_for(timeout=10000)
                else:
                    checked(page, "GET", path, 200)
                    print(f"Producción · {role}: fixture fuera de la página del listado; consulta directa autorizada.", flush=True)
                print(f"Producción · {role}: sesión independiente; expediente, finanzas, evidencia, reuniones y PDF; ciclo ajeno 403.", flush=True)
            print("Producción · Coordinadora: Profile 8, Equipo y expediente inventariado verificados.")
        finally:
            chromium.close()


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--assign"], ["--exercise"]):
            raise RuntimeError("Uso: sia-verify-production-roles.py [--assign|--exercise]")
        run(sys.argv[1:] == ["--assign"], exercise=sys.argv[1:] == ["--exercise"])
    except (KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
    except Error:
        sys.exit("El navegador no completó la comprobación de roles. Revisá la sesión de Clerk.")
