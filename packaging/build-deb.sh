#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 022
stage=$(mktemp -d)
chmod 755 "$stage"
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$stage"' EXIT
install -Dm644 packaging/control "$stage/DEBIAN/control"
sh packaging/stage-linux.sh "$stage"
mkdir -p dist
export SOURCE_DATE_EPOCH=1704067200
dpkg-deb --root-owner-group --build "$stage" dist/jarvis-ai-amd64.deb
sh packaging/checksums.sh
