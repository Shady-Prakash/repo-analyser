"""Save GitHub OAuth app keys to .env so "Sign in with GitHub" works.

Run from the project folder:
    .venv/bin/python setup_signin.py

The client secret is typed without being shown, and is written only to .env
(which .gitignore keeps out of Git).
"""
from __future__ import annotations

import re
from getpass import getpass
from pathlib import Path

ENV = Path(__file__).with_name(".env")


def set_values(text: str, values: dict) -> str:
    for key, value in values.items():
        line = f"{key}={value}"
        pattern = re.compile(rf"^{re.escape(key)}=.*$", re.M)
        if pattern.search(text):
            text = pattern.sub(lambda _: line, text)
        else:
            text = text.rstrip("\n") + f"\n{line}\n"
    return text


def main() -> int:
    print("GitHub sign-in setup for Repo Analyser\n")
    print("1. Open https://github.com/settings/applications/new")
    print("2. Homepage URL:                http://127.0.0.1:8000")
    print("   Authorization callback URL:  http://127.0.0.1:8000/auth/callback")
    print("3. Click 'Register application', then 'Generate a new client secret'.\n")

    client_id = input("Client ID: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{10,64}", client_id):
        print("That doesn't look like a client ID (e.g. Ov23li...). Nothing was saved.")
        return 1
    secret = getpass("Client secret (hidden as you type): ").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{20,80}", secret):
        print("That doesn't look like a client secret (40 letters and numbers). Nothing was saved.")
        return 1
    public_url = input("Site address [http://127.0.0.1:8000]: ").strip().rstrip("/") or "http://127.0.0.1:8000"

    text = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    ENV.write_text(set_values(text, {
        "GITHUB_CLIENT_ID": client_id,
        "GITHUB_CLIENT_SECRET": secret,
        "PUBLIC_URL": public_url,
    }), encoding="utf-8")
    ENV.chmod(0o600)
    print(f"\nSaved to {ENV.name}. A server started with --reload picks it up by itself;")
    print("otherwise restart it. Then reload the page and click 'Sign in'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
