#!/usr/bin/env python3
"""Publish the IVR routes and the basenames of their demo recordings."""
import json

from ivr_config import ROOT, audio_names, read_yaml

ivr = read_yaml(ROOT / "config/ivr.yaml")
audio_names(ivr)
demo = {
    "nodes": {
        name: {key: value for key, value in node.items() if key in ("keys", "next", "audio")}
        for name, node in ivr["nodes"].items()
    },
    "prompts": ivr["prompts"],
    "maxRingAttempts": ivr["settings"]["max_ring_attempts"],
}
(ROOT / "docs/routes.json").write_text(json.dumps(demo, indent=2) + "\n", encoding="utf-8", newline="\n")
