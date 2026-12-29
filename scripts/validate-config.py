#!/usr/bin/env python3
import argparse
from pathlib import Path
import sys

from ivr_config import ConfigError, ROOT, load


def main():
    parser = argparse.ArgumentParser(description="Validate IVR routing, service schedules and PCM prompts.")
    parser.add_argument("--mode", choices=("demo", "production"), default="demo")
    parser.add_argument("--config-dir", type=Path, default=ROOT / "config")
    parser.add_argument("--sound-dir", type=Path, default=ROOT / "sounds")
    args = parser.parse_args()
    try:
        load(args.mode, args.config_dir, args.sound_dir)
    except ConfigError as error:
        sys.exit(f"Invalid configuration: {error}")
    print(f"IVR configuration and PCM prompts valid ({args.mode}).")


if __name__ == "__main__":
    main()
