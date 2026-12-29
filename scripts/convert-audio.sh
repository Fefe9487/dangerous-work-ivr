#!/bin/sh
set -eu
if [ "$#" -ne 2 ]; then
    echo "Usage: $0 source-audio sounds/zh-TW/prompt.wav" >&2
    exit 2
fi
if [ "$1" = "$2" ]; then
    echo "Use a separate output file." >&2
    exit 2
fi
ffmpeg -hide_banner -loglevel error -n -i "$1" -map 0:a:0 -map_metadata -1 -vn \
    -ac 1 -ar 8000 -c:a pcm_s16le "$2"
