#!/usr/bin/env bash
set -euo pipefail
version="${1:-0.0.30}"
case "$version" in
  0.0.29) digest=9b79537d6096747979ea1d63d92a14aacd4a041ab8e1b4c6e8e74329ab421083 ;;
  0.0.30) digest=634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab ;;
  *) echo "Unsupported Blood version" >&2; exit 2 ;;
esac
[[ "$(uname -s)" == Linux && "$(uname -m)" == x86_64 ]] || { echo "Linux x86_64 required" >&2; exit 2; }
cd "$(dirname "$0")/.."
mkdir -p .toolchains
dest="$PWD/.toolchains/$version"
[[ ! -e "$dest" ]] || { echo "Toolchain exists; inspect or remove it explicitly: $dest" >&2; exit 2; }
tmp=$(mktemp -d "$PWD/.toolchains/fetch.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --proto '=https' --tlsv1.2 --max-time 180 \
  -o "$tmp/release.tar.gz" "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-linux-x86_64.tar.gz"
printf '%s  %s\n' "$digest" "$tmp/release.tar.gz" | sha256sum -c -
mkdir "$tmp/extracted"
tar -xzf "$tmp/release.tar.gz" -C "$tmp/extracted"
test -x "$tmp/extracted/blood"
mv "$tmp/extracted" "$dest"
"$dest/blood" --version
