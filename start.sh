#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
if [ -x .venv/bin/python ]; then
    exec .venv/bin/python -m jarvis "$@"
fi
exec python3 -m jarvis "$@"
