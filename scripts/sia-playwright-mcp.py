"""Start the SIA-only Playwright bridge using the desktop keyring."""

import os
import sys

import gi

gi.require_version("Secret", "1")
from gi.repository import Secret


def main():
    schema = Secret.Schema.new(
        "app.neuroboard.sia",
        Secret.SchemaFlags.NONE,
        {"service": Secret.SchemaAttributeType.STRING},
    )
    attributes = {"service": "playwright-profile-8"}
    token = Secret.password_lookup_sync(schema, attributes, None)
    if not token:
        sys.exit("Falta el token de Playwright de Profile 8 en el llavero institucional local.")

    env = dict(os.environ, PLAYWRIGHT_MCP_EXTENSION_TOKEN=token)
    command = [
        "npx", "--yes", "--package", "@playwright/mcp@0.0.86", "playwright-mcp",
        "--extension", "--browser", "chrome", "--profile-dir-name", "Profile 8",
        "--no-webmcp",
    ]
    os.execvpe(command[0], command, env)


if __name__ == "__main__":
    main()
