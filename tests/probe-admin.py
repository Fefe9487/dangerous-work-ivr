"""Exercise the running local operator interface without editing the schedule."""
import base64
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

root = Path(__file__).resolve().parents[1]
url = "http://127.0.0.1:8080/"
token = (root / ".env.admin").read_text(encoding="utf-8").strip()
auth = "Basic " + base64.b64encode(("admin:" + token).encode()).decode()


def request(path="", form=None, authorization=None):
    headers = {"Authorization": authorization} if authorization else {}
    body = urlencode(form).encode() if form else None
    try:
        with urlopen(Request(url + path, data=body, headers=headers), timeout=18) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


assert request()[0] == 401
code, html = request(authorization=auth)
assert code == 200 and "套用已儲存的排程" in html and token not in html and "SIP_PASSWORD" not in html
assert request("save", {"mode": "demo"}, auth)[0] == 403
csrf = re.search(r'name="csrf" value="([^"]+)"', html)[1]
revision = re.search(r'name="revision" value="([^"]+)"', html)[1]
before = [(root / "config" / name).read_bytes() for name in ("business-hours.yaml", "holidays.yaml")]
invalid = {"mode": "demo", "csrf": csrf, "revision": revision, "monday": "18:00-09:00"}
assert request("save", invalid, auth)[0] == 400
after = [(root / "config" / name).read_bytes() for name in ("business-hours.yaml", "holidays.yaml")]
assert before == after
code, html = request("apply", {"mode": "demo", "csrf": csrf}, auth)
assert code == 200 and "Asterisk 已載入目前設定" in html
print("PASS admin login, CSRF denial, invalid schedule rejection and live dialplan reload.")
