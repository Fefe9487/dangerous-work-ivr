"""Call the real Asterisk over UDP; verify routing, media and cleanup."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import time

from sip_client import IP, Phone, udp

TRACE = Path("/var/log/asterisk/test")


class Call:
    def __init__(self, phone, *, target="7000", register=True):
        self.phone = phone
        self.position = len(TRACE.read_text()) if TRACE.exists() else 0
        if register:
            assert phone.register() == 200
        assert phone.dial(target) == 200
        self.expect("M0_FIRST")
        phone.media()

    def expect(self, marker, timeout=15):
        cutoff = time.monotonic() + timeout
        suffix = f"IVR_TEST {marker}"
        while time.monotonic() < cutoff:
            if TRACE.exists():
                lines = TRACE.read_text()[self.position:]
                for line in lines.splitlines(keepends=True):
                    self.position += len(line)
                    if line.rstrip().endswith(suffix):
                        time.sleep(0.10)
                        return self
            time.sleep(0.05)
        tail = TRACE.read_text()[-2400:] if TRACE.exists() else "No test log"
        raise AssertionError(f"Trace event {marker} missing:\n{tail}")

    def key(self, digit, marker, timeout=15):
        self.phone.digit(digit)
        return self.expect(marker, timeout)

    def tech(self, item="1"):
        return self.key("3", "T0").key(item, "T" + item).expect("T5")


def active_channels():
    result = subprocess.check_output([
        "asterisk", "-C", "/run/ivr/asterisk.conf", "-rx", "core show channels count",
    ], text=True)
    return int(result.split()[0])


def wait_released():
    for _ in range(40):
        if active_channels() == 0:
            return
        time.sleep(0.15)
    raise AssertionError(f"{active_channels()} channels still active")


def routes():
    with Phone() as phone:
        call = Call(phone)
        call.key("9", "M0").key("0", "SCOPE").expect("M0", timeout=25)
        call.key("1", "P0").key("9", "P0")
        for item in "1234":
            call.key(item, "P" + item).key("9", "P" + item).key("2", "P0")
        call.key("4", "P4").key("*", "M0").key("1", "P0").key("*", "M0")
        call.key("2", "L0").key("9", "L0").key("*", "M0")
        phone.hangup()
    with Phone(codec=8) as phone:
        call = Call(phone)
        call.key("2", "L0").key("2", "MISSED L0")
        call.expect("READ L0").key("2", "MISSED L0").expect("E0")
        phone.wait_bye()
    with Phone() as phone:
        call = Call(phone)
        call.key("1", "P0").key("1", "P1").key("#", "E0")
        phone.wait_bye()
    with Phone() as phone:
        call = Call(phone).key("3", "T0").key("9", "T0")
        for item in "1234":
            call.key(item, "T" + item).expect("T5")
            call.key("9", "T" + item).expect("T5").key("*", "T0")
        call.key("*", "M0").tech("2").key("3", "L0").key("#", "E0")
        phone.wait_bye()
    with Phone() as phone:
        Call(phone).tech().key("1", "E0")
        phone.wait_bye()
    wait_released()
    print("PASS M0/P0/P1-P4/L0/T0/T1-T5, repeat/back/hangup and G.711 A-law/μ-law RTP", flush=True)


def errors():
    with Phone() as phone:
        call = Call(phone).key("8", "MISSED M0_FIRST").expect("READ M0_FIRST").key("8", "MISSED M0_FIRST")
        call.expect("E0")
        phone.wait_bye()
    with Phone() as phone:
        call = Call(phone).expect("MISSED M0_FIRST", timeout=90)
        call.expect("MISSED M0_FIRST", timeout=60).expect("E0")
        phone.wait_bye()
    wait_released()
    print("PASS invalid and timeout count toward two attempts", flush=True)


def ring():
    with Phone() as phone:
        Call(phone).tech().key("2", "H0").expect("H2", timeout=30).key("*", "M0")
        phone.hangup()
    for mode in ("busy", "ignore", "redirect"):
        with udp(port=49999) as destination, Phone("2001") as agent, agent.agent(mode) as listener, Phone() as phone:
            destination.settimeout(0.5)
            call = Call(phone).tech().key("2", "H0").expect("H2", timeout=35)
            assert listener.invited.is_set(), mode
            if mode == "ignore":
                assert listener.cancelled.wait(2), "Unanswered branch should be cancelled"
            if mode == "busy":
                call.key("1", "H0").expect("H2").key("1", "H0").expect("H2_LIMIT")
                call.key("#", "E0")
                phone.wait_bye()
            else:
                phone.hangup()
            if mode == "redirect":
                with destination:
                    try:
                        destination.recv(32768)
                    except TimeoutError:
                        pass
                    else:
                        raise AssertionError("Asterisk followed the arbitrary SIP redirect")
        wait_released()
    with Phone("2001") as a1, a1.agent("ignore") as first, Phone("2002") as a2, a2.agent("accept") as second:
        with Phone() as caller, Phone() as other:
            Call(caller).tech().key("2", "H0").expect("RING 2002", timeout=30)
            assert second.acked.wait(5)
            assert first.invited.wait(3) and first.cancelled.wait(3)
            reply = caller.in_dialog("REFER", {"Refer-To": "<sip:7000@127.0.0.1>"})
            assert reply in (400, 403, 405, 501, 603), reply
            caller.hangup()
            wait_released()
            Call(other).tech().key("2", "H0").expect("RING 2002", timeout=30)
            other.hangup()
    wait_released()
    print("PASS agents offline, 486, no answer, retry cap, parallel ring, answer and redirect/REFER rejection",
          flush=True)


def security():
    with Phone(password="invalid-registration-password") as bad:
        assert bad.register() in (401, 403)
        assert bad.dial() in (401, 403)
    with Phone("unregistered", password="unused-password") as anonymous:
        assert anonymous.dial(auth=False) in (401, 403, 404)
    for user in ("9001", "2001", "fxo1001"):
        with Phone(user) as phone:
            assert phone.register() == 200
            for target in ("2001", "0912345678", "9999999"):
                assert phone.dial(target) in (403, 404), (user, target)
            if user == "2001":
                assert phone.dial("7000") in (403, 404)
            if user == "fxo1001":
                assert phone.dial("7000") == 200
                phone.media()
                phone.hangup()
    wait_released()
    print("PASS authentication, anonymous denial, allowed FXO SIP entry and outbound denial", flush=True)


def fixed_fxo():
    with Phone("fxo1001", source_ip="127.0.0.2") as gateway:
        assert gateway.register() == 200
        gateway.from_user = "synthetic-pstn-id"
        assert gateway.dial("7000") == 200
        gateway.media()
        gateway.hangup()
    with Phone("fxo1001") as wrong_source:
        assert wrong_source.dial("7000") in (401, 403, 404)
    wait_released()
    print("PASS FXO source IP binding and digest authentication with alternate From identity", flush=True)


def parallel():
    with Phone() as registrar:
        assert registrar.register() == 200

    def start(_):
        phone = Phone()
        if phone.dial() != 200:
            phone.__exit__(None, None, None)
            raise AssertionError("Concurrent IVR call rejected")
        return phone

    with ThreadPoolExecutor(max_workers=4) as pool:
        calls = list(pool.map(start, range(4)))
        try:
            for phone in calls:
                phone.media()
            assert active_channels() == 4
            with Phone() as extra:
                assert extra.dial() in (480, 486, 503)
        finally:
            for phone in calls:
                phone.hangup()
                phone.__exit__(None, None, None)
    wait_released()
    print("PASS 4 concurrent SIP calls, capacity limit, and channel release", flush=True)


def bridge_media():
    frame = bytes(range(40, 120)) * 2
    with Phone("2001") as agent, agent.agent("accept") as listener, Phone() as caller:
        Call(caller).tech().key("2", "H0").expect("RING 2001", timeout=30)
        assert listener.acked.wait(5)
        for _ in range(16):
            caller.send_rtp(caller.codec, frame)
            caller.timestamp += 160
            time.sleep(0.02)
        agent.rtp.settimeout(3)
        for _ in range(60):
            packet, source = agent.rtp.recvfrom(2048)
            if len(set(packet[12:])) > 10:
                agent.remote_rtp = source
                break
        else:
            raise AssertionError("No caller RTP at the answered agent endpoint")
        caller.rtp.setblocking(False)
        for _ in range(2000):
            try:
                caller.rtp.recv(2048)
            except BlockingIOError:
                break
        for _ in range(16):
            agent.send_rtp(agent.codec, frame)
            agent.timestamp += 160
            time.sleep(0.02)
        caller.media()
        caller.hangup()
    wait_released()
    print("PASS actual RTP in both directions across the answered agent bridge", flush=True)


def absolute_limit():
    start = time.monotonic()
    with Phone() as caller:
        Call(caller)
        caller.wait_bye(timeout=22)
    seconds = time.monotonic() - start
    assert 13 <= seconds <= 21, seconds
    wait_released()
    print("PASS absolute time limit hung up during an active menu", flush=True)


def closed(label):
    with Phone("2001") as agent, agent.agent("accept") as listener, Phone() as phone:
        call = Call(phone).tech().key("2", "H0").expect("H1").key("9", "H1")
        call.key("*", "M0").tech("4").key("2", "H0").expect("H1").key("#", "E0")
        phone.wait_bye()
        assert not listener.invited.is_set(), label
    wait_released()
    print(f"PASS closed with registered agent: {label}", flush=True)


def open_at(label):
    with Phone("2001") as agent, agent.agent("accept") as listener, Phone() as phone:
        Call(phone).tech().key("2", "H0").expect("RING 2001", timeout=30)
        assert listener.acked.wait(5), label
        phone.hangup()
    wait_released()
    print(f"PASS open with registered agent: {label}", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("scenario", choices=("routes", "errors", "ring", "security", "fixed_fxo", "parallel", "bridge_media", "absolute_limit", "closed", "open"))
    cli.add_argument("label", nargs="?", default="")
    args = cli.parse_args()
    if args.scenario == "closed":
        closed(args.label)
    elif args.scenario == "open":
        open_at(args.label)
    else:
        globals()[args.scenario]()
