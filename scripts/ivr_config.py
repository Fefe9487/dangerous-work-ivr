"""Strict parsing shared by the generator, CLI validation, and local administration."""
from datetime import date, datetime
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import wave

import yaml
from yaml.constructor import ConstructorError

ROOT = Path(__file__).resolve().parents[1]
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
TECH = ("T1", "T2", "T3", "T4")
AGENTS = ("2001", "2002")
ACCOUNTS = (*AGENTS, "9001", "fxo1001")
PROMPTS = ("opening", "scope", "maintenance", "invalid", "closing", "transfer")
MENU_KEYS = {
    "M0": dict(zip("12390", ("P0", "L0", "T0", "M0", "SCOPE"))),
    "P0": dict(zip("12349*", ("P1", "P2", "P3", "P4", "P0", "M0"))),
    "L0": {"9": "L0", "*": "M0", "#": "E0"},
    "T0": dict(zip("12349*", (*TECH, "T0", "M0"))),
    "T5": dict(zip("1239*", ("E0", "H0", "L0", "TECH_PREVIOUS", "T0"))),
    "H1": {"9": "H1", "*": "M0", "#": "E0"},
    "H2": {"1": "H0", "*": "M0", "#": "E0"},
    "H2_LIMIT": {"*": "M0", "#": "E0"},
    **{p: {"9": p, "2": "P0", "*": "M0", "#": "E0"} for p in ("P1", "P2", "P3", "P4")},
}
PRIVATE_NETWORKS = tuple(map(ipaddress.IPv4Network, (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
)))


class ConfigError(ValueError):
    pass


class UniqueKeysLoader(yaml.SafeLoader):
    pass


def unique_mapping(loader, node):
    out = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, (str, date)):
            raise ConstructorError(None, None, "quote keys such as DTMF digits", key_node.start_mark)
        if key in out:
            raise ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        out[key] = loader.construct_object(value_node)
    return out


UniqueKeysLoader.add_constructor("tag:yaml.org,2002:map", unique_mapping)


def parse_yaml(source, label):
    try:
        return yaml.load(source, Loader=UniqueKeysLoader)
    except (yaml.YAMLError, RecursionError) as error:
        raise ConfigError(f"{label}: {error}") from error


def read_yaml(path):
    try:
        return parse_yaml(path.read_text(encoding="utf-8"), path.name)
    except (OSError, UnicodeError) as error:
        raise ConfigError(f"could not load {path.name}") from error


def keys(mapping, expected, label):
    if not isinstance(mapping, dict) or set(mapping) != set(expected):
        raise ConfigError(f"{label}: required keys {', '.join(expected)}")
    return mapping


def boolean(value, label):
    if type(value) is not bool:
        raise ConfigError(f"{label}: use true or false")
    return value


def interval_list(items, label):
    if not isinstance(items, list):
        raise ConfigError(f"{label}: use a list of HH:MM-HH:MM windows")
    bounds = []
    for value in items:
        if not isinstance(value, str) or not re.fullmatch(
            r"(?:[01][0-9]|2[0-3]):[0-5][0-9]-(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)", value
        ):
            raise ConfigError(f"{label}: use HH:MM-HH:MM with end <= 24:00")
        start, end = (int(part.replace(":", "")) for part in value.split("-"))
        if start >= end:
            raise ConfigError(f"{label}: start must precede end")
        bounds.append((start, end))
    ordered = sorted(bounds)
    if any(first[1] > second[0] for first, second in zip(ordered, ordered[1:])):
        raise ConfigError(f"{label}: overlapping windows")
    return ordered


def iso_date(value):
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise ConfigError("holidays: use a valid YYYY-MM-DD date")


def schedule(hours, holidays):
    keys(hours, ("timezone", "approved", "suspend_agents", "maintenance_announcement", "demo", "production"),
         "business-hours")
    if hours["timezone"] != "Asia/Taipei":
        raise ConfigError("business-hours.timezone: use Asia/Taipei")
    for name in ("approved", "suspend_agents", "maintenance_announcement"):
        boolean(hours[name], f"business-hours.{name}")
    weekly = {}
    for mode in ("demo", "production"):
        days = keys(hours[mode], DAYS, f"business-hours.{mode}")
        weekly[mode] = [interval_list(days[day], f"{mode}.{day}") for day in DAYS]
    keys(holidays, ("closed", "workdays"), "holidays")
    if not isinstance(holidays["closed"], list) or not isinstance(holidays["workdays"], dict):
        raise ConfigError("holidays: closed must be a list and workdays must be a date-to-windows mapping")
    closed = {iso_date(value) for value in holidays["closed"]}
    workdays = {}
    for value, windows in holidays["workdays"].items():
        day = iso_date(value)
        if day in workdays:
            raise ConfigError(f"holidays.workdays: duplicate date {day}")
        workdays[day] = interval_list(windows, f"holidays.workdays.{day}")
    return weekly, closed, workdays


def audio_names(ivr):
    keys(ivr, ("settings", "prompts", "nodes"), "ivr")
    settings = keys(ivr["settings"], (
        "input_timeout_seconds", "max_call_seconds", "max_ivr_calls",
        "ring_seconds", "max_ring_attempts", "agents",
    ), "ivr.settings")
    ranges = {
        "input_timeout_seconds": (1, 30), "max_call_seconds": (15, 3600),
        "max_ivr_calls": (1, 16), "ring_seconds": (2, 60), "max_ring_attempts": (1, 5),
    }
    for name, (low, high) in ranges.items():
        value = settings[name]
        if type(value) is not int or not low <= value <= high:
            raise ConfigError(f"ivr.settings.{name}: use an integer between {low} and {high}")
    assigned = settings["agents"]
    if (not isinstance(assigned, list) or not 1 <= len(assigned) <= len(AGENTS)
            or any(agent not in AGENTS for agent in assigned) or len(set(assigned)) != len(assigned)):
        raise ConfigError("ivr.settings.agents: use one or more distinct reserved agent IDs")
    prompts = keys(ivr["prompts"], PROMPTS, "ivr.prompts")
    nodes = keys(ivr["nodes"], (*MENU_KEYS, *TECH), "ivr.nodes")
    files = list(prompts.values())
    for name, node in nodes.items():
        is_tech = name in TECH
        keys(node, ("audio", "next" if is_tech else "keys"), f"ivr.nodes.{name}")
        if is_tech and node["next"] != "T5":
            raise ConfigError(f"{name}: expected next T5")
        if not is_tech and node["keys"] != MENU_KEYS[name]:
            raise ConfigError(f"{name}: key mapping differs from the approved routing specification")
        if not isinstance(node["audio"], list) or not 1 <= len(node["audio"]) <= 4:
            raise ConfigError(f"{name}: provide 1 to 4 prompt basenames")
        files.extend(node["audio"])
    if any(not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", name) for name in files):
        raise ConfigError("prompt names: use lowercase letters, numbers and hyphens, without .wav")
    return set(files)


def check_audio(files, sound_dir, mode):
    demo_hashes = set()
    if mode == "production":
        demo_hashes = {hashlib.sha256(p.read_bytes()).digest() for p in (sound_dir / "test").glob("*.wav")}
    directory = sound_dir / ("test" if mode == "demo" else "zh-TW")
    for name in sorted(files):
        audio = directory / f"{name}.wav"
        try:
            with wave.open(str(audio), "rb") as wav:
                if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels(), wav.getcomptype()) != (8000, 2, 1, "NONE"):
                    raise ConfigError(f"{audio.name}: expected PCM 8000 Hz, 16-bit, mono")
                if not 0 < wav.getnframes() <= 8000 * 180:
                    raise ConfigError(f"{audio.name}: expected duration above 0 and at most 180 seconds")
                if len(wav.readframes(wav.getnframes())) != wav.getnframes() * 2:
                    raise ConfigError(f"{audio.name}: truncated PCM data")
        except (OSError, EOFError, wave.Error) as error:
            raise ConfigError(f"{audio.relative_to(sound_dir)}: missing or unreadable WAV") from error
        if demo_hashes and hashlib.sha256(audio.read_bytes()).digest() in demo_hashes:
            raise ConfigError(f"{audio.name}: bundled demo recording cannot be used in production")
    return directory


def load(mode, config_dir=ROOT / "config", sound_dir=ROOT / "sounds"):
    if mode not in ("demo", "production"):
        raise ConfigError("IVR_MODE: use demo or production")
    ivr = read_yaml(config_dir / "ivr.yaml")
    hours = read_yaml(config_dir / "business-hours.yaml")
    holidays = read_yaml(config_dir / "holidays.yaml")
    periods = schedule(hours, holidays)
    names = audio_names(ivr)
    has_demo_audio = any((sound_dir / "test").glob("*.wav"))
    directory = check_audio(names, sound_dir, mode) if mode == "production" or has_demo_audio else None
    return ivr, hours, periods, directory


def private_ip(value, label):
    try:
        ip = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as error:
        raise ConfigError(f"{label}: use an IPv4 address") from error
    if not any(ip in network for network in PRIVATE_NETWORKS):
        raise ConfigError(f"{label}: use loopback or a private IPv4 address")
    return str(ip)


def flag(env, name, default="no"):
    value = env.get(name, default)
    if value not in ("yes", "no"):
        raise ConfigError(f"{name}: use yes or no")
    return value == "yes"


def runtime(env=os.environ):
    mode = env.get("IVR_MODE", "demo")
    binding = private_ip(env.get("IVR_BIND_IP", "127.0.0.1"), "IVR_BIND_IP")
    address = private_ip(env.get("IVR_ADVERTISE_IP", "127.0.0.1"), "IVR_ADVERTISE_IP")
    trace = flag(env, "IVR_TEST_TRACE")
    clock = env.get("IVR_TEST_NOW")
    if (trace or clock) and (mode != "demo" or binding != "127.0.0.1" or address != "127.0.0.1"):
        raise ConfigError("test trace and clock are allowed only in loopback demo mode")
    if clock:
        try:
            fake_time = datetime.fromisoformat(clock)
            if fake_time.tzinfo is None:
                raise ValueError
            clock = int(fake_time.timestamp())
        except (ValueError, OverflowError) as error:
            raise ConfigError("IVR_TEST_NOW: use an ISO timestamp with offset") from error
    accounts = dict.fromkeys(AGENTS, "from-agent")
    if flag(env, "IVR_ENABLE_TEST_CALLER", "yes" if mode == "demo" else "no"):
        if mode == "production":
            raise ConfigError("disable the test caller in production")
        accounts["9001"] = "from-test"
    fxo_ip = env.get("IVR_FXO_SOURCE_IP", "")
    if flag(env, "IVR_ENABLE_FXO"):
        if fxo_ip:
            fxo_ip = private_ip(fxo_ip, "IVR_FXO_SOURCE_IP")
        elif mode == "production":
            raise ConfigError("IVR_FXO_SOURCE_IP is required for production FXO")
        accounts["fxo1001"] = "from-fxo"
    else:
        fxo_ip = ""
    passwords = {}
    for account in accounts:
        label = f"SIP_PASSWORD_{account.upper()}"
        password = env.get(label, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", password) or len(set(password)) < 12:
            raise ConfigError(f"{label}: generate a random value with scripts/init-env.py")
        if password in passwords.values():
            raise ConfigError(f"{label}: account credentials must be distinct")
        passwords[account] = password
    local_net = env.get("IVR_LOCAL_NET", "")
    if local_net:
        try:
            network = ipaddress.IPv4Network(local_net)
        except ValueError as error:
            raise ConfigError("IVR_LOCAL_NET: use a private IPv4 CIDR") from error
        if not any(network.subnet_of(allowed) for allowed in PRIVATE_NETWORKS):
            raise ConfigError("IVR_LOCAL_NET: use a private IPv4 CIDR")
        local_net = str(network)
    return {
        "mode": mode, "address": address, "trace": trace, "clock": clock, "accounts": accounts,
        "passwords": passwords, "fxo_ip": fxo_ip, "local_net": local_net,
    }
