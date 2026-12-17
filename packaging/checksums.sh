#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for file in dist/jarvis-ai-amd64.deb dist/jarvis-ai-x86_64.rpm dist/jarvis-ai-*.pkg.tar.zst; do
    if [ -f "$file" ]; then sha256sum "$file"; fi
done >dist/SHA256SUMS
