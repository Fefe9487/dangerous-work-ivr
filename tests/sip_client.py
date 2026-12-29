"""Small UDP SIP and RFC4733 fixture for loopback integration tests."""
from contextlib import ExitStack
import hashlib
import os
import re
import socket
import struct
import threading
import time
import uuid

SERVER = ("127.0.0.1", 5060)
IP = "127.0.0.1"


def identifier():
    return uuid.uuid4().hex


def md5(text):
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def parse(packet):
    head, _, body = packet.decode(errors="replace").partition("\r\n\r\n")
    first, *lines = head.split("\r\n")
    headers = {}
    for line in lines:
        name, _, value = line.partition(":")
        headers[name.lower()] = value.strip()
    return first, headers, body


def make_packet(first, headers, sdp=""):
    body = [first, *[f"{key}: {value}" for key, value in headers.items()]]
    if sdp:
        body.append("Content-Type: application/sdp")
    body.extend((f"Content-Length: {len(sdp)}", "", sdp))
    return "\r\n".join(body).encode()


def digest(method, uri, user, password, challenge):
    fields = {key: quoted or plain for key, quoted, plain in re.findall(
        r'(\w+)=(?:"([^"]*)"|([^,\s]+))', challenge
    )}
    realm, nonce = fields["realm"], fields["nonce"]
    assert fields.get("algorithm", "MD5") == "MD5"
    ha1 = md5(f"{user}:{realm}:{password}")
    ha2 = md5(f"{method}:{uri}")
    params = f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}"'
    if fields.get("qop"):
        assert "auth" in fields["qop"].split(",")
        count, cnonce = "00000001", identifier()
        value = md5(f"{ha1}:{nonce}:{count}:{cnonce}:auth:{ha2}")
        params += f', qop=auth, nc={count}, cnonce="{cnonce}"'
    else:
        value = md5(f"{ha1}:{nonce}:{ha2}")
    if fields.get("opaque"):
        params += f', opaque="{fields["opaque"]}"'
    return f'{params}, response="{value}", algorithm=MD5'


def udp(ip=IP, port=0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((ip, port))
    return sock


class Phone:
    def __init__(self, user="9001", password=None, codec=0, source_ip=IP):
        self.user = user
        self.password = password if password is not None else os.environ[f"SIP_PASSWORD_{user.upper()}"]
        self.codec = codec
        self.source_ip = source_ip
        self.from_user = user
        self.stack = ExitStack()
        self.sip = self.stack.enter_context(udp(source_ip))
        self.rtp = self.stack.enter_context(udp(source_ip))
        self.sip_port = self.sip.getsockname()[1]
        self.rtp_port = self.rtp.getsockname()[1]
        self.contact = f"sip:{user}@{self.source_ip}:{self.sip_port}"
        self.cseq = 0
        self.seq = 100
        self.timestamp = 1000
        self.ssrc = uuid.uuid4().int & 0xffffffff
        self.dialog = None
        self.remote_rtp = None
        self.rtp_type = 101

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.stack.close()

    def sdp(self):
        encoding = "PCMA" if self.codec == 8 else "PCMU"
        values = ["v=0", f"o=- 1 1 IN IP4 {self.source_ip}", "s=IVR SIP test", f"c=IN IP4 {self.source_ip}", "t=0 0",
                  f"m=audio {self.rtp_port} RTP/AVP {self.codec} 101", f"a=rtpmap:{self.codec} {encoding}/8000",
                  "a=rtpmap:101 telephone-event/8000", "a=fmtp:101 0-16", "a=sendrecv", ""]
        return "\r\n".join(values)

    def headers(self, method, target, *, call_id, tag, branch=None, to=None):
        return {
            "Via": f"SIP/2.0/UDP {self.source_ip}:{self.sip_port};rport;branch=z9hG4bK{branch or identifier()}",
            "Max-Forwards": "70",
            "From": f"<sip:{self.from_user}@{IP}>;tag={tag}",
            "To": to or f"<{target}>",
            "Call-ID": call_id,
            "CSeq": f"{self.cseq} {method}",
            "Contact": f"<{self.contact}>",
        }

    def send(self, method, uri, headers, sdp=""):
        self.sip.sendto(make_packet(f"{method} {uri} SIP/2.0", headers, sdp), SERVER)

    def final(self, method, call_id, timeout=5):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.sip.settimeout(max(0.01, until - time.monotonic()))
            first, reply, body = parse(self.sip.recv(32768))
            if (first.startswith("SIP/2.0 ") and reply.get("cseq") == f"{self.cseq} {method}"
                    and reply.get("call-id") == call_id):
                status = int(first.split()[1])
                if status >= 200:
                    return status, reply, body
        raise AssertionError(f"no final response for {method}")

    def request(self, method, user, *, expires=None, auth=True):
        call_id, from_tag = identifier(), identifier()
        target = f"sip:{user}@{IP}"
        uri = f"sip:{IP}" if method == "REGISTER" else target
        authorization = ""
        for attempt in range(2):
            self.cseq += 1
            branch = identifier()
            headers = self.headers(method, target, call_id=call_id, tag=from_tag, branch=branch)
            if expires is not None:
                headers["Expires"] = str(expires)
            if authorization:
                headers["Authorization"] = authorization
            self.send(method, uri, headers, self.sdp() if method == "INVITE" else "")
            status, reply, body = self.final(method, call_id)
            if method == "INVITE":
                ack_uri = uri
                if status == 200:
                    ack_uri = re.search(r"<(sip:[^>]+)>", reply["contact"])[1]
                self.send("ACK", ack_uri, self.headers(
                    "ACK", target, call_id=call_id, tag=from_tag,
                    branch=branch if status >= 300 else None, to=reply["to"],
                ))
                if status == 200:
                    self.dialog = (ack_uri, target, call_id, from_tag, reply["to"])
                    ip = re.search(r"(?m)^c=IN IP4 ([0-9.]+)", body)[1]
                    port = re.search(r"(?m)^m=audio (\d+)", body)[1]
                    self.remote_rtp = (ip, int(port))
                    assert ip == IP, f"Unexpected loopback SDP address {ip}"
                    self.rtp_type = int(re.search(r"(?mi)^a=rtpmap:(\d+) telephone-event/8000", body)[1])
                    for _ in range(8):
                        self.send_rtp(self.codec, bytes([0xd5 if self.codec == 8 else 0xff]) * 160)
                        self.timestamp += 160
                        time.sleep(0.02)
            if status != 401 or not auth or attempt == 1:
                return status
            authorization = digest(method, uri, self.user, self.password, reply["www-authenticate"])
        raise AssertionError("unreachable")

    def register(self, expires=120):
        return self.request("REGISTER", self.user, expires=expires)

    def dial(self, target="7000", *, auth=True):
        return self.request("INVITE", target, auth=auth)

    def send_rtp(self, payload_type, data, marker=False):
        self.rtp.sendto(struct.pack(
            "!BBHII", 0x80, payload_type | (0x80 if marker else 0), self.seq, self.timestamp, self.ssrc
        ) + data, self.remote_rtp)
        self.seq = (self.seq + 1) % 65536

    def digit(self, key):
        event = "0123456789*#".index(key)
        for index in range(1, 9):
            ended = index >= 6
            flags = 10 | (0x80 if ended else 0)
            self.send_rtp(self.rtp_type, struct.pack("!BBH", event, flags, 160 * min(index, 6)), index == 1)
            time.sleep(0.02)
        self.timestamp += 1600

    def media(self, *, require_non_silent=True):
        self.rtp.settimeout(3)
        for _ in range(70):
            packet = self.rtp.recv(2048)
            if packet[1] & 0x7f == self.codec and (not require_non_silent or len(set(packet[12:])) > 4):
                return
        raise AssertionError(f"No non-silent RTP with codec payload {self.codec}")

    def in_dialog(self, method, extra=None):
        uri, target, call_id, tag, to = self.dialog
        self.cseq += 1
        self.send(method, uri, self.headers(method, target, call_id=call_id, tag=tag, to=to) | (extra or {}))
        result = self.final(method, call_id)[0]
        if method == "BYE":
            self.dialog = None
        return result

    def hangup(self):
        if self.dialog:
            assert self.in_dialog("BYE") == 200

    def wait_bye(self, timeout=45):
        self.sip.settimeout(timeout)
        while True:
            data, sender = self.sip.recvfrom(32768)
            first, headers, _ = parse(data)
            if first.startswith("BYE ") and headers["call-id"] == self.dialog[2]:
                self.respond(200, "OK", headers, sender)
                self.dialog = None
                return

    def respond(self, code, reason, request, sender, *, tag=None, sdp="", contact=None):
        headers = {name: request[name.lower()] for name in ("Via", "From", "To", "Call-ID", "CSeq")}
        if tag and ";tag=" not in headers["To"]:
            headers["To"] += f";tag={tag}"
        if contact:
            headers["Contact"] = f"<{contact}>"
        message = make_packet(f"SIP/2.0 {code} {reason}", headers, sdp)
        self.sip.sendto(message, sender)

    def agent(self, mode):
        return Agent(self, mode)


class Agent:
    def __init__(self, phone, mode):
        self.phone = phone
        self.mode = mode
        self.stop = threading.Event()
        self.invited = threading.Event()
        self.acked = threading.Event()
        self.cancelled = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def __enter__(self):
        assert self.phone.register() == 200
        self.thread.start()
        return self

    def __exit__(self, *exception):
        self.stop.set()
        self.thread.join(2)
        if self.error:
            raise self.error
        assert self.phone.register(expires=0) == 200

    def serve(self):
        phone = self.phone
        pending = None
        call_tag = identifier()
        try:
            while not self.stop.is_set():
                phone.sip.settimeout(0.2)
                try:
                    data, sender = phone.sip.recvfrom(32768)
                except TimeoutError:
                    continue
                method, headers, _ = parse(data)
                if method.startswith("INVITE "):
                    self.invited.set()
                    pending = (headers, sender)
                    if self.mode == "busy":
                        phone.respond(486, "Busy Here", headers, sender, tag=call_tag)
                    elif self.mode == "ignore":
                        phone.respond(180, "Ringing", headers, sender, tag=call_tag, contact=phone.contact)
                    elif self.mode == "redirect":
                        phone.respond(302, "Moved Temporarily", headers, sender, tag=call_tag,
                                      contact=f"sip:arbitrary@{IP}:49999")
                    else:
                        phone.respond(200, "OK", headers, sender, tag=call_tag,
                                      sdp=phone.sdp(), contact=phone.contact)
                elif method.startswith("ACK "):
                    self.acked.set()
                elif method.startswith("CANCEL "):
                    phone.respond(200, "OK", headers, sender, tag=call_tag)
                    if pending:
                        phone.respond(487, "Request Terminated", *pending, tag=call_tag)
                    self.cancelled.set()
                elif method.startswith("BYE "):
                    phone.respond(200, "OK", headers, sender)
        except Exception as error:
            self.error = error
