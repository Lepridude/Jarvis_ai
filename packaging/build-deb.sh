#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 022
stage=$(mktemp -d)
chmod 755 "$stage"
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$stage"' EXIT
base="$stage/usr/lib/jarvis-ai"
install -Dm644 packaging/control "$stage/DEBIAN/control"
install -Dm755 packaging/launcher.py "$base/launcher.py"
install -Dm644 requirements.txt "$base/requirements.txt"
for path in jarvis/*.py jarvis/static/*; do
    install -Dm644 "$path" "$base/$path"
done
install -Dm644 packaging/jarvis-ai.desktop "$stage/usr/share/applications/jarvis-ai.desktop"
install -Dm644 jarvis/static/mark.svg "$stage/usr/share/icons/hicolor/scalable/apps/jarvis-ai.svg"
install -Dm644 LICENSE "$stage/usr/share/doc/jarvis-ai/copyright"
install -Dm644 NOTICE "$stage/usr/share/doc/jarvis-ai/NOTICE"
mkdir -p "$stage/usr/bin" dist
ln -s ../lib/jarvis-ai/launcher.py "$stage/usr/bin/jarvis-ai"
export SOURCE_DATE_EPOCH=1704067200
dpkg-deb --root-owner-group --build "$stage" dist/jarvis-ai-amd64.deb
sha256sum dist/jarvis-ai-amd64.deb >dist/SHA256SUMS
