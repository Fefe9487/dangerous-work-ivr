"""Verify a real call through the Compose-published loopback ports."""
from pathlib import Path

from sip_client import Phone

root = Path(__file__).resolve().parents[1]
entries = (root / ".env").read_text(encoding="utf-8").splitlines()
secret = next(line.split("=", 1)[1] for line in entries if line.startswith("SIP_PASSWORD_9001="))
with Phone(password=secret) as caller:
    assert caller.register() == 200
    assert caller.dial("7000") == 200
    caller.media(require_non_silent=False)
    caller.digit("1")
    caller.hangup()
print("PASS published SIP registration, 7000 answer, RTP and BYE.")
