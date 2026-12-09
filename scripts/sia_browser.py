"""Verify the institutional Chrome session without exporting its credentials."""

import json
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path


ORIGINS = {
    "staging": "https://sia.dev.neuroboard.app",
    "production": "https://sia.neuroboard.app",
}


@contextmanager
def browser(environment, *, url=None):
    launcher = Path(__file__).with_name("sia-playwright-mcp.py")
    process = subprocess.Popen(
        [sys.executable, str(launcher)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    serial = 0

    def send(message):
        process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        process.stdin.flush()

    def call(method, params):
        nonlocal serial
        serial += 1
        send({"id": serial, "method": method, "params": params})
        for line in process.stdout:
            message = json.loads(line)
            if message.get("id") == serial:
                result = message.get("result")
                if not result or result.get("isError"):
                    raise RuntimeError(f"Falló {params.get('name', method)}; comprobá Profile 8.")
                return result
        raise RuntimeError("Playwright cerró la conexión.")

    try:
        call("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "sia-session-check", "version": "1"},
        })
        send({"method": "notifications/initialized"})
        call("tools/call", {
            "name": "browser_navigate",
            "arguments": {"url": url or ORIGINS[environment] + "/sign-in"},
        })
        def evaluate(function):
            result = call("tools/call", {
                "name": "browser_evaluate", "arguments": {"function": function},
            })
            return "\n".join(item.get("text", "") for item in result["content"]).split("### Ran")[0]

        yield evaluate
    finally:
        process.terminate()
        process.wait(timeout=5)


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ORIGINS:
        sys.exit("Uso: sia_browser.py {staging|production}")
    environment = sys.argv[1]
    with browser(environment) as evaluate:
        output = evaluate("""async () => {
            const response = await fetch('/api/sia/me');
            const role = response.ok ? (await response.json()).role : 'none';
            return `SIA_SESSION:${response.status}:${role}`;
        }""")
        match = re.search(r"SIA_SESSION:(\d{3}):(Coordinadora|Gestor|Emprendedor|none)", output)
        if not match:
            raise RuntimeError("La respuesta de SIA no pudo verificarse.")
        status, role = match.groups()
        print(f"SIA {environment} · Profile 8 · HTTP {status} · {role}")
        return 0 if status == "200" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        sys.exit(str(error))
