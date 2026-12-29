#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
archive="backups/ivr-$(date -u +%Y%m%dT%H%M%SZ)-$$.tar.gz"
tar -czf "$archive" config sounds/zh-TW .env.example
tar -tzf "$archive" >/dev/null
echo "$archive"
