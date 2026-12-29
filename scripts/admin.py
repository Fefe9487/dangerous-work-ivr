#!/usr/bin/env python3
"""Loopback-only IVR administration. Uses the operator's Docker context."""
import argparse
import base64
import binascii
import getpass
import hashlib
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit

import yaml

from ivr_config import ConfigError, DAYS, ROOT, read_yaml, schedule

HOURS = ROOT / "config/business-hours.yaml"
HOLIDAYS = ROOT / "config/holidays.yaml"
DAY_LABELS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
CSRF = secrets.token_urlsafe(32)
STYLE = """
:root{color-scheme:light;--ink:#13253b;--blue:#245bc8;--line:#d9e1eb;--soft:#eef3f9}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#f5f7fa;font:15px/1.55 system-ui,sans-serif}
header{background:#142b4a;color:white;padding:28px max(24px,calc((100% - 1000px)/2))}
header h1{font-size:25px;margin:0 0 6px}header p{margin:0;color:#c9d9f1}main{max-width:1048px;margin:auto;padding:24px}
.card{background:white;border:1px solid var(--line);border-radius:12px;padding:20px;margin-bottom:16px}
.status{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h2{font-size:18px;margin:0 0 12px}.status h2{margin:0}
small,.help{color:#475a72}label{display:block;font-weight:600}input,textarea{font:inherit;color:inherit}
input[type=text],textarea{width:100%;padding:9px 11px;border:1px solid #aab9cf;border-radius:6px;background:#fff}
.week{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}
.actions,.flags,nav{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin:12px 0}
a{color:var(--blue)}nav a{background:var(--soft);text-decoration:none;padding:6px 11px;border-radius:6px}
nav a[aria-current=page]{background:#dce8ff;color:#123b83;font-weight:700}
button{font:inherit;font-weight:700;padding:8px 14px;border-radius:6px;border:1px solid #245bc8;background:white;color:#17418b;cursor:pointer}
button.primary{background:#245bc8;color:white}.message{border-left:4px solid #245bc8;background:#edf4ff;padding:12px;margin:0 0 14px}
.message.error{border-color:#a52e2e;background:#fff0ef;color:#7d2626}
code{font-size:.95em}
"""


def revision():
    return hashlib.sha256(HOURS.read_bytes() + b"\0" + HOLIDAYS.read_bytes()).hexdigest()


def atomic_write(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stage:
        temporary = Path(stage.name)
        stage.write(data)
        stage.flush()
        os.fsync(stage.fileno())
    try:
        if os.name != "nt":
            temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def docker(*args):
    return subprocess.run(("docker", "compose", *args), cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", timeout=12, check=False)


def service_status():
    try:
        result = docker("ps", "--status", "running", "--format", "{{.Health}}", "ivr")
        if result.returncode == 0:
            return {
                "healthy": "運行中，健康檢查通過", "starting": "啟動中",
                "unhealthy": "運行中，健康檢查未通過",
            }.get(result.stdout.strip(), "IVR 容器未運行")
    except (OSError, subprocess.SubprocessError):
        pass
    return "無法讀取 Docker 狀態"


def render(mode, message="", error=False):
    hours = read_yaml(HOURS)
    holidays = read_yaml(HOLIDAYS)
    schedule(hours, holidays)
    navigation = "".join(
        f'<a href="/?mode={key}" aria-current="{("page" if key == mode else "false")}">{label}</a>'
        for key, label in (("production", "正式排程"), ("demo", "示範排程"))
    )
    days = "".join(
        f'<label>{label}<input name="{day}" type="text" value="{escape(", ".join(hours[mode][day]))}" '
        'placeholder="09:00-12:30, 13:30-17:00"></label>'
        for day, label in zip(DAYS, DAY_LABELS)
    )
    flags = "".join(
        f'<label><input type="checkbox" name="{name}" {"checked" if hours[name] else ""}> {label}</label>'
        for name, label in (
            ("approved", "正式服務時段已核定"),
            ("suspend_agents", "暫停人工接聽"),
            ("maintenance_announcement", "進線播放維護公告"),
        )
    )
    closed = escape("\n".join(map(str, holidays["closed"])))
    makeup = escape("\n".join(f'{day} = {", ".join(windows)}' for day, windows in holidays["workdays"].items()))
    notice = f'<p class="message {"error" if error else ""}" role="status">{escape(message)}</p>' if message else ""
    csrf = f'<input type="hidden" name="csrf" value="{CSRF}">'
    view = f'<input type="hidden" name="mode" value="{mode}">'
    return f"""<!doctype html>
<html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>危險作業通報｜IVR 管理</title><style>{STYLE}</style>
<header><h1>危險作業通報 IVR</h1><p>服務狀態與人工接聽排程</p></header>
<main>{notice}
<section class="card status"><div><h2>服務狀態</h2><p>{service_status()}</p></div>
<form method="post" action="/apply">{csrf}{view}<button type="submit">套用已儲存的排程</button></form></section>
<form method="post" action="/save">{csrf}{view}<input type="hidden" name="revision" value="{revision()}">
<section class="card"><h2>人工服務排程</h2><nav aria-label="排程模式">{navigation}</nav>
<p class="help">臺北時間。使用 24 小時制，午休可用兩個時段分開。留空代表休息。變更服務時段後請同步更新 m0-scope 與 h1 語音檔。</p>
<div class="week">{days}</div><div class="flags">{flags}</div></section>
<section class="card"><h2>假日與補班</h2>
<div class="grid"><label>停班日期<textarea name="closed" rows="5" placeholder="2026-12-25">{closed}</textarea></label>
<label>補班日期與時段<textarea name="workdays" rows="5" placeholder="2026-12-26 = 09:00-17:00">{makeup}</textarea></label></div>
<p class="help">每行一筆。停班優先於同日補班。儲存後可在上方套用。</p>
<div class="actions"><button class="primary" type="submit">儲存排程</button></div></section></form></main></html>"""


def items(text):
    return [part.strip() for part in text.split(",") if part.strip()]


def save(form, mode):
    if form.get("revision", [""])[0] != revision():
        raise ConfigError("排程檔已更新。請重新載入後再編輯。")
    hours = read_yaml(HOURS)
    hours[mode] = {day: items(form.get(day, [""])[0]) for day in DAYS}
    for name in ("approved", "suspend_agents", "maintenance_announcement"):
        hours[name] = name in form
    holidays = {
        "closed": [line.strip() for line in form.get("closed", [""])[0].splitlines() if line.strip()],
        "workdays": {},
    }
    for line in form.get("workdays", [""])[0].splitlines():
        if not line.strip():
            continue
        day, equals, windows = map(str.strip, line.partition("="))
        if not equals or day in holidays["workdays"]:
            raise ConfigError("補班請使用 YYYY-MM-DD = HH:MM-HH:MM，每個日期一筆。")
        holidays["workdays"][day] = items(windows)
    schedule(hours, holidays)
    old_hours = HOURS.read_bytes()
    new_hours = yaml.safe_dump(hours, sort_keys=False, allow_unicode=True).encode()
    new_holidays = yaml.safe_dump(holidays, sort_keys=False, allow_unicode=True).encode()
    atomic_write(HOURS, new_hours)
    try:
        atomic_write(HOLIDAYS, new_holidays)
    except OSError:
        atomic_write(HOURS, old_hours)
        raise


class Admin(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def headers_secure(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")

    def permitted(self):
        host = self.headers.get("Host", "")
        if host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
            self.send_error(403)
            return False
        scheme, _, value = self.headers.get("Authorization", "").partition(" ")
        try:
            credential = base64.b64decode(value, validate=True) if scheme.lower() == "basic" else b""
        except (ValueError, binascii.Error):
            credential = b""
        if not secrets.compare_digest(credential, self.server.credential):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="IVR Admin", charset="UTF-8"')
            self.headers_secure()
            self.end_headers()
            return False
        return True

    def page(self, mode, message="", status=200):
        try:
            body = render(mode, message, error=status >= 400).encode()
        except (ConfigError, OSError):
            self.send_error(500, "Could not load validated schedules")
            return
        self.send_response(status)
        self.headers_secure()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.permitted():
            return
        url = urlsplit(self.path)
        if url.path != "/":
            self.send_error(404)
            return
        mode = parse_qs(url.query).get("mode", ["production"])[0]
        self.page(mode if mode in ("demo", "production") else "production")

    def do_POST(self):
        if not self.permitted():
            return
        origin = self.headers.get("Origin")
        if origin and origin != f'http://{self.headers["Host"]}':
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 24000 or self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError
            form = parse_qs(self.rfile.read(size).decode(), max_num_fields=24)
        except (ValueError, UnicodeError):
            self.send_error(400)
            return
        if not secrets.compare_digest(form.get("csrf", [""])[0].encode(), CSRF.encode()):
            self.send_error(403)
            return
        mode = form.get("mode", ["production"])[0]
        if mode not in ("demo", "production"):
            self.send_error(400)
            return
        try:
            if self.path == "/save":
                save(form, mode)
                self.page(mode, "排程已儲存，請按「套用已儲存的排程」。")
            elif self.path == "/apply":
                result = docker("exec", "-T", "ivr", "python3", "/app/scripts/generate-dialplan.py", "--reload")
                if result.returncode:
                    self.page(mode, "套用失敗。請檢查容器狀態、設定及語音檔。", 409)
                else:
                    self.page(mode, "Asterisk 已載入目前設定。")
            else:
                self.send_error(404)
        except ConfigError as error:
            self.page(mode, str(error), 400)
        except (OSError, subprocess.SubprocessError):
            self.page(mode, "無法完成變更。請檢查檔案權限與容器狀態。", 503)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Loopback-only operator UI")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--password-file", type=Path, help="read the operator password from a local file")
    parser.add_argument("--initialize-password", action="store_true", help="create the password file and exit")
    args = parser.parse_args()
    if args.initialize_password:
        if args.password_file is None:
            parser.error("--initialize-password needs --password-file")
        try:
            fd = os.open(args.password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            parser.error("the password file already exists")
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(secrets.token_urlsafe(32) + "\n")
        print("Created the operator password file.")
        raise SystemExit(0)
    if not 1024 <= args.port <= 65535:
        parser.error("choose a port between 1024 and 65535")
    if args.password_file:
        password = args.password_file.read_text(encoding="utf-8").strip()
    else:
        password = os.environ.get("IVR_ADMIN_PASSWORD") or getpass.getpass("IVR admin password: ")
    if len(password) < 16:
        parser.error("use an operator password at least 16 characters long")
    with HTTPServer(("127.0.0.1", args.port), Admin) as server:
        server.credential = f"admin:{password}".encode()
        print(f"IVR admin: http://127.0.0.1:{args.port}/", flush=True)
        server.serve_forever()
