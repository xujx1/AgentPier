#!/bin/sh
# Stage the public Linux amd64 dependencies only. No site or tracing secrets needed.
set -eu
cd "$(dirname "$0")/.."
umask 077
dir="$PWD/.local/engine/assets"
mkdir -p "$dir/wheels"
download_checked() {
    file="$dir/$1"
    if [ ! -s "$file" ]; then
        echo "Downloading $1" >&2
        if ! curl --disable --fail --silent --show-error --location --retry 2 --connect-timeout 15 --speed-limit 1024 --speed-time 30 --max-time 1200 --proto '=https' --proto-redir '=https' "$2" -o "$file.part"; then
            echo "Download failed. Place the verified file at $file and retry. Expected SHA-256 $3" >&2
            exit 1
        fi
        printf '%s  %s\n' "$3" "$file.part" | shasum -a 256 --check -
        mv "$file.part" "$file"
    fi
    printf '%s  %s\n' "$3" "$file" | shasum -a 256 --check -
}
download_checked smol.gguf https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/09816acd5d99df7be770d85ea30822623dab342c/SmolLM2-135M-Instruct-Q4_K_M.gguf 2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d
if [ ! -f "$dir/temporal" ]; then
    download_checked temporal-linux.tar.gz https://github.com/temporalio/cli/releases/download/v1.11.0/temporal_cli_1.11.0_linux_amd64.tar.gz aa4f18975ef08c367052549568e06f94038a6c3755c4581fa1556f5eb62fa24f
    tar -xzf "$dir/temporal-linux.tar.gz" -C "$dir" temporal
fi
printf '%s  %s\n' 0b7d64209a7783f271bddabfb2065bd6022c7137edbd7b0d9acab5f023509c7b "$dir/temporal" | shasum -a 256 --check -
python3 -m pip download --disable-pip-version-check --only-binary=:all: --platform manylinux2014_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux_2_28_x86_64 --python-version 312 --implementation cp --abi cp312 --abi abi3 --abi none -d "$dir/wheels" --require-hashes -r runtime/engine/linux-amd64.txt
# npm on macOS rejects Linux binaries without --force. Never execute package scripts.
cp runtime/engine/package.json runtime/engine/package-lock.json "$dir/"
npm ci --prefix "$dir" --ignore-scripts --no-audit --no-fund --omit=optional --force

# Pi is also required by Dockerfile. Keep this separate from the local model.
pi="$PWD/.local/pi"
mkdir -p "$pi"
cp runtime/pi/package.json runtime/pi/package-lock.json "$pi/"
npm ci --prefix "$pi" --ignore-scripts --no-audit --no-fund
