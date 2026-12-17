#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for file in dist/jarvis-ai-amd64.deb dist/jarvis-ai-x86_64.rpm dist/jarvis-ai-*.pkg.tar.zst; do
    if [ -f "$file" ]; then sha256sum "$file"; fi
done >dist/SHA256SUMS
if [ -f dist/jarvis-ai-x86_64.rpm ]; then
    version=$(awk '/^Version:/{print $2}' packaging/jarvis-ai.spec)
    hash=$(awk '/jarvis-ai-x86_64.rpm$/{print $1}' dist/SHA256SUMS)
    printf '{"version":"%s","sha256":"%s"}\n' "$version" "$hash" >dist/fedora.json
fi
