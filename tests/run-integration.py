#!/usr/bin/env python3
"""Run isolated SIP scenarios with real Asterisk clocks pinned per fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import struct
import sys
from tempfile import TemporaryDirectory
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from ivr_config import audio_names, read_yaml
MON = "2026-12-28"
FRI = "2026-12-25"
SAT = "2026-12-26"
SUN = "2026-12-27"
CASES = {
    "routes": ("routes", MON, "10:00"),
    "errors": ("errors", MON, "10:00"),
    "ring": ("ring", MON, "10:00"),
    "security": ("security", MON, "10:00"),
    "fixed-fxo": ("fixed_fxo", MON, "10:00"),
    "parallel": ("parallel", MON, "10:00"),
    "bridge-media": ("bridge_media", MON, "10:00"),
    "absolute-limit": ("absolute_limit", MON, "10:00"),
    "saturday": ("closed", SAT, "10:00"),
    "sunday": ("closed", SUN, "10:00"),
    "holiday": ("closed", FRI, "10:00"),
    "suspended": ("closed", MON, "10:00"),
    "closing-time": ("closed", MON, "17:00"),
    "lunch": ("closed", MON, "12:30"),
    "lunch-reopen": ("open", MON, "13:30"),
    "makeup": ("open", SAT, "09:00"),
}


def command(*args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, text=True, encoding="utf-8", **kwargs)


def test_signals(config, directory):
    """Temporary non-speech samples for verifying the RTP playback path."""
    directory.mkdir(parents=True)
    frames = b"".join(struct.pack("<h", int(1800 * math.sin(2 * math.pi * 440 * i / 8000)))
                      for i in range(9600))
    for name in audio_names(read_yaml(config)):
        with wave.open(str(directory / f"{name}.wav"), "wb") as output:
            output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            output.writeframes(frames)


def run_case(name):
    scenario, day, clock = CASES[name]
    with TemporaryDirectory(prefix="ivr-test-") as temporary:
        path = Path(temporary) / "config"
        shutil.copytree(ROOT / "config", path)
        ivr = (path / "ivr.yaml").read_text(encoding="utf-8")
        ivr = ivr.replace("input_timeout_seconds: 10", "input_timeout_seconds: 2")
        ivr = ivr.replace("max_ivr_calls: 8", "max_ivr_calls: 4")
        ivr = ivr.replace("ring_seconds: 20", "ring_seconds: 3")
        if name == "absolute-limit":
            ivr = ivr.replace("max_call_seconds: 900", "max_call_seconds: 15")
            ivr = ivr.replace("input_timeout_seconds: 2", "input_timeout_seconds: 25")
        (path / "ivr.yaml").write_text(ivr, encoding="utf-8")
        days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        hours = {
            "timezone": "Asia/Taipei", "approved": False, "suspend_agents": name == "suspended",
            "maintenance_announcement": False,
            "demo": {day: ["09:00-12:30", "13:30-17:00"] if i < 5 else [] for i, day in enumerate(days)},
            "production": dict.fromkeys(days, []),
        }
        holidays = {"closed": [FRI] if name == "holiday" else [],
                    "workdays": {SAT: ["09:00-17:00"]} if name == "makeup" else {}}
        for filename, data in (("business-hours.yaml", hours), ("holidays.yaml", holidays)):
            (path / filename).write_text(json.dumps(data, indent=2), encoding="utf-8")
        sounds = Path(temporary) / "sounds"
        test_signals(path / "ivr.yaml", sounds / "test")
        env = os.environ | {"IVR_TEST_CONFIG": path.as_posix(), "IVR_TEST_SOUNDS": sounds.as_posix()}
        compose = ("docker", "compose", "-f", "docker-compose.yml", "-f", "tests/compose.test.yml")
        options = {
            "IVR_MODE": "demo", "IVR_BIND_IP": "127.0.0.1", "IVR_ADVERTISE_IP": "127.0.0.1",
            "IVR_ENABLE_FXO": "yes", "IVR_FXO_SOURCE_IP": "127.0.0.2" if name == "fixed-fxo" else "",
            "IVR_ENABLE_TEST_CALLER": "yes",
            "IVR_TEST_TRACE": "yes", "IVR_TEST_NOW": f"{day}T{clock}:00+08:00",
        }
        flags = [item for key, value in options.items() for item in ("-e", f"{key}={value}")]
        created = command(*compose, "run", "--rm", "--no-deps", "-d", *flags, "ivr", env=env, capture_output=True)
        container = created.stdout.strip()
        try:
            for _ in range(40):
                check = subprocess.run(["docker", "exec", container, "/app/scripts/healthcheck.sh"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if check.returncode == 0:
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError(f"{name}: Asterisk did not become ready")
            result = command("docker", "exec", container, "python3", "/app/tests/integration.py", scenario, name,
                             capture_output=True)
            print(result.stdout.strip(), flush=True)
        except (RuntimeError, subprocess.CalledProcessError) as error:
            stderr = getattr(error, "stderr", None)
            if stderr:
                print(stderr, flush=True)
            logs = subprocess.run(["docker", "logs", "--tail", "25", container], capture_output=True,
                                  text=True, encoding="utf-8")
            if logs.stderr:
                print(logs.stderr, flush=True)
            if logs.stdout:
                print(logs.stdout, flush=True)
            raise
        finally:
            subprocess.run(["docker", "stop", "--time", "2", container], stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3, 4), default=3)
    parser.add_argument("cases", nargs="*", default=list(CASES))
    args = parser.parse_args()
    if any(name not in CASES for name in args.cases):
        parser.error("cases: " + ", ".join(CASES))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(run_case, args.cases))
