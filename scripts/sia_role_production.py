"""Open an isolated Playwright session using the institutional desktop keyring."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit

import gi
from playwright.sync_api import Error, TimeoutError, sync_playwright
from sia_browser import browser as institutional_browser

gi.require_version("Secret", "1")
from gi.repository import Secret


ORIGIN = "https://sia.neuroboard.app"
ROLES = ("Gestor", "Emprendedor")


def credential(role, update=None):
    schema = Secret.Schema.new(
        "app.neuroboard.sia", Secret.SchemaFlags.NONE,
        {"service": Secret.SchemaAttributeType.STRING},
    )
    attributes = {"service": f"production-role-{role.lower()}"}
    if update is not None:
        if not Secret.password_store_sync(
            schema, attributes, Secret.COLLECTION_DEFAULT, f"SIA producción · {role}", json.dumps(update), None
        ):
            raise RuntimeError("No se pudo actualizar el llavero.")
        return update
    value = Secret.password_lookup_sync(schema, attributes, None)
    if not value:
        raise RuntimeError(f"No existe credencial local de {role}.")
    return json.loads(value)


def authenticate(page, record):
    page.goto(ORIGIN + "/sign-in", wait_until="domcontentloaded")
    page.wait_for_function("() => window.Clerk?.loaded")
    outcome = page.evaluate("""async ({email, password}) => {
        try {
            const result = await window.Clerk.client.signIn.create({identifier:email, password, strategy:'password'});
            if (result.status === 'complete') await window.Clerk.setActive({session:result.createdSessionId});
            if (result.status === 'needs_client_trust') {
                const factor = result.supportedSecondFactors.find(item => item.strategy === 'email_code');
                if (!factor) return 'email_device_verification_unavailable';
                const prepared = await result.prepareSecondFactor({strategy:'email_code', emailAddressId:factor.emailAddressId});
                if (prepared.status !== 'needs_client_trust' && prepared.status !== 'needs_second_factor') return prepared.status;
                return 'device_email_sent';
            }
            return result.status;
        } catch (error) {
            return error.errors?.[0]?.code ?? 'error';
        }
    }""", {"email": record["email"], "password": record["password"]})
    if outcome != "device_email_sent":
        return outcome
    code = device_code(record["email"])
    if not code:
        return "device_email_code_not_found"
    return page.evaluate("""async code => {
        try {
            const result = await window.Clerk.client.signIn.attemptSecondFactor({strategy:'email_code', code});
            if (result.status === 'complete') await window.Clerk.setActive({session:result.createdSessionId});
            return result.status;
        } catch (error) {
            return error.errors?.[0]?.code ?? 'error';
        }
    }""", code)


def device_code(email):
    if not re.fullmatch(r"[A-Za-z0-9._-]+\+sia-(gestor|emprendedor)-[0-9a-f]+@gmail\.com", email):
        raise RuntimeError("La verificación solo admite los alias sintéticos inventariados.")
    search = quote(f"to:{email} newer_than:1d")
    url = "https://mail.google.com/mail/u/0/#search/" + search
    with institutional_browser("production", url=url) as evaluate:
        result = evaluate("""async () => {
            if (location.hostname !== 'mail.google.com') return 'SIA_CODE_MISSING';
            for (let i = 0; i < 32; i++) {
                const panel = document.querySelector('[role=main]');
                const subject = [...(panel?.querySelectorAll('h2') ?? [])]
                    .find(node => /code|código|verif/i.test(node.textContent))?.textContent ?? '';
                const code = subject.match(/\\b\\d{6}\\b/)?.[0];
                const sender = [...(panel?.querySelectorAll('[email]') ?? [])]
                    .some(node => /@(?:clerk\\.com|clerk\\.neuroboard\\.app|accounts\\.neuroboard\\.app|neuroboard\\.app)$/i.test(node.getAttribute('email')));
                if (sender && /code|código|verif/i.test(subject)) {
                    const fallback = panel.innerText.match(/(?:verification code|código de verificación)[^\\d\\n]{0,35}\\s*(\\d{6})\\b/i)?.[1];
                    if (code || fallback) return 'SIA_CODE:' + (code || fallback);
                }
                if (!subject) {
                    const row = [...document.querySelectorAll('tr')].find(node => node.offsetWidth && /code|código|verif/i.test(node.innerText));
                    if (row) row.click();
                }
                await new Promise(resolve => setTimeout(resolve, 500));
            }
            return 'SIA_CODE_MISSING';
        }""")
    match = re.search(r"SIA_CODE:(\d{6})", result)
    return match[1] if match else None


def accept(page, record, role):
    url = urlsplit(record.get("invitation_url", ""))
    if url.scheme != "https" or url.hostname not in {"accounts.neuroboard.app", "clerk.neuroboard.app", "sia.neuroboard.app"}:
        return "invitation_link_missing"
    page.goto(record["invitation_url"], wait_until="domcontentloaded")
    target = urlsplit(page.url)
    if target.scheme != "https" or target.hostname not in {"accounts.neuroboard.app", "sia.neuroboard.app"}:
        return "unexpected_invitation_destination"
    password = page.locator("input[type=password]").first
    try:
        print(f"{role}: Chrome abrió la invitación oficial. Si aparece un desafío, completalo en esta ventana.", flush=True)
        password.wait_for(timeout=300000)
        password.fill(record["password"])
        page.locator("form").filter(has=password).locator("button[type=submit]").first.click(timeout=8000)
        page.wait_for_url(lambda current: urlsplit(current).hostname == "sia.neuroboard.app", timeout=15000)
    except TimeoutError:
        return "invitation_form_or_challenge_pending"
    response = page.request.get(ORIGIN + "/api/sia/me", max_redirects=0)
    return "complete" if response.ok else authenticate(page, record)


def browser_executable():
    return subprocess.check_output(
        ["node", "-p", "require('@playwright/test').chromium.executablePath()"],
        cwd=Path(os.environ.get("SIA_QA_DIR", Path.home() / ".local/share/sia-qa")),
        text=True, timeout=10,
    ).strip()


@contextmanager
def native_chrome(playwright):
    with tempfile.TemporaryDirectory(prefix="sia-clerk-", dir="/tmp/opencode") as directory:
        with subprocess.Popen(
            [
                "google-chrome", f"--user-data-dir={directory}",
                "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                "--no-first-run", "--no-default-browser-check", "--new-window", "about:blank",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as process:
            try:
                endpoint = Path(directory) / "DevToolsActivePort"
                for _ in range(100):
                    if endpoint.is_file() and endpoint.stat().st_size:
                        break
                    if process.poll() is not None:
                        raise RuntimeError("Google Chrome cerró antes de abrir la invitación.")
                    time.sleep(0.1)
                if not endpoint.is_file():
                    raise RuntimeError("Google Chrome no publicó su conexión local.")
                port = int(endpoint.read_text().splitlines()[0])
                browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                try:
                    yield browser.contexts[0].pages[0]
                finally:
                    browser.close()
            finally:
                process.terminate()
                process.wait(timeout=10)


def verify_identity(page, role, record):
    response = page.request.get(ORIGIN + "/api/sia/me", max_redirects=0)
    if not response.ok:
        raise RuntimeError(f"SIA {role}: HTTP {response.status}")
    user = response.json()
    if user["role"] != role or user["email"].lower() != record["email"].lower():
        raise RuntimeError("La sesión no corresponde al rol ni al alias institucional esperado.")
    return user


def open_role(chromium, role, record):
    context = chromium.new_context(base_url=ORIGIN, storage_state=record.get("browser_state"))
    page = context.new_page()
    if record.get("browser_state"):
        page.goto(ORIGIN + "/sign-in", wait_until="domcontentloaded")
        page.wait_for_function("() => window.Clerk?.loaded")
        response = page.request.get("/api/sia/me", max_redirects=0)
        if response.ok:
            return page, "complete"
        context.close()
        page = chromium.new_page(base_url=ORIGIN)
    return page, authenticate(page, record)


def main():
    role = sys.argv[1] if len(sys.argv) > 1 else ""
    mode = sys.argv[2] if len(sys.argv) > 2 else ""
    if role not in ROLES or mode not in {"", "--open", "--accept"}:
        raise RuntimeError("Uso: sia_role_production.py {Gestor|Emprendedor} [--open|--accept]")
    record = credential(role)
    with sync_playwright() as playwright:
        if mode == "--accept" and not record.get("active"):
            with native_chrome(playwright) as page:
                finish(page, role, record, accept(page, record, role))
            return
        browser = playwright.chromium.launch(executable_path=browser_executable(), headless=mode != "--open")
        try:
            page, outcome = open_role(browser, role, record)
            finish(page, role, record, outcome)
            if mode == "--open":
                page.goto(ORIGIN)
                if not page.is_closed():
                    page.wait_for_event("close", timeout=0)
        finally:
            browser.close()


def finish(page, role, record, outcome):
    if outcome != "complete":
        raise RuntimeError(f"Clerk {role}: {outcome}")
    user = verify_identity(page, role, record)
    record["active"] = True
    record["sia_id"] = user["id"]
    record.pop("invitation_url", None)
    record["browser_state"] = page.context.storage_state()
    credential(role, record)
    print(f"SIA production · HTTP 200 · {role}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
    except (Error, OSError, subprocess.SubprocessError):
        sys.exit("No se completó la sesión de Clerk. Revisá la ventana oficial y su conexión.")
