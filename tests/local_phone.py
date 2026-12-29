#!/usr/bin/env python3
"""Loopback-only, keypad-only test phone for the real 7000 SIP service."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from queue import Empty, Full, Queue
import secrets
import select
import struct
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from sip_client import Phone, parse

ROOT = Path(__file__).resolve().parents[1]
PAGE = Path(__file__).with_suffix(".html")


def secret():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("SIP_PASSWORD_9001="):
            return line.partition("=")[2]
    raise RuntimeError("Missing SIP password for test extension 9001")


def linear(sample):
    value = sample ^ 255
    magnitude = (((value & 15) << 3) + 132) << ((value >> 4) & 7)
    return 132 - magnitude if value & 128 else magnitude - 132


PCM = tuple(struct.pack("<h", linear(sample)) for sample in range(256))
SILENCE = bytes([255]) * 160


def decode(packet):
    if len(packet) < 12 or (packet[1] & 127) != 0:
        return b""
    offset = 12 + 4 * (packet[0] & 15)
    if packet[0] & 16 and len(packet) >= offset + 4:
        offset += 4 + 4 * int.from_bytes(packet[offset + 2:offset + 4], "big")
    end = len(packet) - (packet[-1] if packet[0] & 32 else 0)
    return b"".join(PCM[byte] for byte in packet[offset:end])


def answer_bye(phone):
    data, source = phone.sip.recvfrom(32768)
    line, headers, _ = parse(data)
    if line.startswith("BYE ") and phone.dialog and headers["call-id"] == phone.dialog[2]:
        phone.respond(200, "OK", headers, source)
        phone.dialog = None
        return True
    return False


def dial(phone):
    if phone.register() != 200 or phone.dial() != 200:
        raise RuntimeError("9001 could not register or 7000 did not answer")


def silence(phone):
    phone.send_rtp(phone.codec, SILENCE)
    phone.timestamp += 160


def receive(phone, duration, audio):
    """Receive current RTP until the time limit or Asterisk BYE."""
    until = monotonic() + duration
    next_silence = monotonic()
    while monotonic() < until:
        two_sockets = (phone.sip, phone.rtp)
        ready, _, _ = select.select(two_sockets, [], [], min(0.02, max(0, until - monotonic())))
        if phone.sip in ready and answer_bye(phone):
            return False
        if phone.rtp in ready:
            pcm = decode(phone.rtp.recv(4096))
            if pcm:
                audio(pcm)
        if monotonic() >= next_silence:
            silence(phone)
            next_silence = monotonic() + 0.02
    return True


class Call:
    def __init__(self):
        self.id = secrets.token_urlsafe(18)
        self.commands = Queue(maxsize=12)
        self.audio = Queue(maxsize=160)
        self.live = Event()
        self.done = Event()
        self.listening = Lock()
        self.state = "dialing"
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()

    def push(self, pcm):
        try:
            self.audio.put_nowait(pcm)
        except Full:
            pass

    def run(self):
        try:
            with Phone(password=secret()) as phone:
                dial(phone)
                self.state = "connected"
                self.live.set()
                until = monotonic() + 900
                while monotonic() < until:
                    try:
                        command = self.commands.get_nowait()
                        if command == "hangup":
                            phone.hangup()
                            break
                        phone.digit(command)
                    except Empty:
                        pass
                    if not receive(phone, 0.06, self.push):
                        break
                if phone.dialog:
                    phone.hangup()
                self.state = "ended"
        except (OSError, RuntimeError, AssertionError, ValueError):
            self.state = "failed"
        finally:
            self.live.set()
            self.done.set()


class LocalPhone(BaseHTTPRequestHandler):
    def log_message(self, message, *args):
        pass

    def trusted(self, modifying=False):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host:
            return False
        if not modifying:
            return True
        origin = self.headers.get("Origin")
        return (origin in (None, "http://" + host)
                and secrets.compare_digest(self.headers.get("X-Demo-Key", "").encode(), self.server.key.encode()))

    def respond(self, code, body, mime="application/json"):
        payload = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if not self.trusted():
            self.send_error(403)
            return
        url = urlsplit(self.path)
        if url.path == "/":
            self.respond(200, PAGE.read_text(encoding="utf-8").replace("__DEMO_KEY__", self.server.key), "text/html")
            return
        call = self.server.call
        if call is None or parse_qs(url.query).get("id") != [call.id]:
            self.send_error(404)
            return
        if url.path == "/state":
            self.respond(200, json.dumps({"state": call.state}))
        elif url.path == "/audio":
            self.stream(call)
        else:
            self.send_error(404)

    def stream(self, call):
        if not call.listening.acquire(blocking=False):
            self.send_error(409)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while not call.done.is_set() or not call.audio.empty():
                try:
                    chunk = call.audio.get(timeout=0.25)
                except Empty:
                    continue
                for _ in range(3):
                    try:
                        chunk += call.audio.get(timeout=0.04)
                    except Empty:
                        break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            if not call.done.is_set():
                try:
                    call.commands.put_nowait("hangup")
                except Full:
                    pass
        finally:
            call.listening.release()

    def do_POST(self):
        if not self.trusted(modifying=True):
            self.send_error(403)
            return
        if self.path == "/dial":
            with self.server.call_lock:
                if self.server.call and not self.server.call.done.is_set():
                    self.respond(409, json.dumps({"error": "已有本機測試通話。"}))
                    return
                self.server.call = call = Call()
            call.live.wait(14)
            if call.state != "connected":
                self.respond(503, json.dumps({"error": "7000 未接通，請確認 IVR 容器運行中。"}))
            else:
                self.respond(200, json.dumps({"id": call.id}))
        elif self.path == "/key":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 200:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                call = self.server.call
                if not call or call.done.is_set() or call.id != body.get("id"):
                    self.send_error(409)
                    return
                key = body["key"]
                if key not in (*"0123456789*#", "hangup"):
                    raise ValueError
                call.commands.put_nowait(key)
            except (ValueError, TypeError, AttributeError, KeyError):
                self.send_error(400)
                return
            except Full:
                self.send_error(429)
                return
            self.respond(200, "{}")
        else:
            self.send_error(404)


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), LocalPhone) as server:
        server.key = secrets.token_urlsafe(32)
        server.call_lock = Lock()
        server.call = None
        print(f"IVR 通話測試 http://127.0.0.1:{port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--port", type=int, default=8081)
    args = cli.parse_args()
    if not 1024 <= args.port <= 65535:
        cli.error("choose a port between 1024 and 65535")
    serve(args.port)
