#!/usr/bin/env python3
"""Create fresh local SIP credentials without displaying them."""
import os
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[1]
source = (root / ".env.example").read_text(encoding="utf-8")
lines = [
    line + secrets.token_urlsafe(32) if line.startswith("SIP_PASSWORD_") else line
    for line in source.splitlines()
]
try:
    fd = os.open(root / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    raise SystemExit(".env already exists; left it in place.")
with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
    output.write("\n".join(lines) + "\n")
print("Created .env. Use a local editor to read the credentials.")
