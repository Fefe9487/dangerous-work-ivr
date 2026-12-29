#!/bin/sh
set -eu
umask 077
cp /app/asterisk/*.conf /run/ivr/
python3 /app/scripts/generate-dialplan.py
exec /usr/sbin/asterisk -C /run/ivr/asterisk.conf -f -q
