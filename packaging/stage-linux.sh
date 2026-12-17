#!/bin/sh
# Shared payload for rpm, pacman and dpkg. Never download or run code as root.
set -eu
stage=${1:?missing package root}
base="$stage/usr/lib/jarvis-ai"
install -Dm755 packaging/launcher.py "$base/launcher.py"
install -Dm644 requirements.txt "$base/requirements.txt"
for path in jarvis/*.py jarvis/static/*; do
    install -Dm644 "$path" "$base/$path"
done
install -Dm644 packaging/jarvis-ai.desktop "$stage/usr/share/applications/jarvis-ai.desktop"
install -Dm644 jarvis/static/mark.svg "$stage/usr/share/icons/hicolor/scalable/apps/jarvis-ai.svg"
install -Dm644 LICENSE "$stage/usr/share/doc/jarvis-ai/copyright"
install -Dm644 NOTICE "$stage/usr/share/doc/jarvis-ai/NOTICE"
mkdir -p "$stage/usr/bin"
ln -s ../lib/jarvis-ai/launcher.py "$stage/usr/bin/jarvis-ai"
