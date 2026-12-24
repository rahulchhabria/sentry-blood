#!/usr/bin/env bash
# Reproducible Linux x86_64 CI toolchain; no global installation or shell edits.
set -euo pipefail
test "$(uname -sm)" = 'Linux x86_64' || { echo 'Requires Linux x86_64' >&2; exit 1; }
root="$(cd "$(dirname "$0")/.." && pwd)/.blood/toolchain"
mkdir -p "$root"
archive="$root/blood-0.0.20-linux-x86_64.tar.gz"
curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 \
  --connect-timeout 30 --max-time 600 --retry 3 \
  https://github.com/anomalyco/blood/releases/download/v0.0.20/blood-0.0.20-linux-x86_64.tar.gz \
  -o "$archive"
printf '%s  %s\n' '84c56ebaf9043debfb346ecb1e1463bfe58f95ad533884f2b26b890d7d7d91c7' "$archive" | sha256sum --check --status
tar -xzf "$archive" -C "$root"
"$root/blood" --version
if [[ -n "${GITHUB_PATH:-}" ]]; then printf '%s\n' "$root" >> "$GITHUB_PATH"; fi
