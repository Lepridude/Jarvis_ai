#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 022
top=$(mktemp -d)
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$top"' EXIT
version=$(awk '/^Version:/{print $2}' packaging/jarvis-ai.spec)
name="jarvis-ai-$version"
mkdir -p "$top/SOURCES" dist
tar -czf "$top/SOURCES/$name.tar.gz" --transform="s|^|$name/|" \
    jarvis/*.py jarvis/static/* requirements.txt LICENSE NOTICE \
    packaging/launcher.py packaging/jarvis-ai.desktop packaging/stage-linux.sh
rpmbuild -bb --define "_topdir $top" packaging/jarvis-ai.spec
install -m644 "$top"/RPMS/x86_64/jarvis-ai-*.rpm dist/jarvis-ai-x86_64.rpm
sh packaging/checksums.sh
