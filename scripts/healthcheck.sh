#!/bin/sh
set -eu
ast() { /usr/sbin/asterisk -C /run/ivr/asterisk.conf -rx "$1"; }
ast 'core show uptime' | grep -q 'System uptime:'
ast 'pjsip show transport ivr-udp' | grep -Eq 'Transport:[[:space:]]+ivr-udp[[:space:]]+udp[[:space:]]'
ast 'pjsip show endpoint 2001' | grep -Eq 'Endpoint:[[:space:]]+2001([[:space:]]|/)'
ast 'dialplan show 7000@from-test' | grep -q 'Goto(ivr-ingress,s,1)'
