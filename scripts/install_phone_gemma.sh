#!/usr/bin/env bash
# Isolated text-only CPU experiment on ARM64 Debian; no Juris credentials.
set -euo pipefail
umask 077
[[ $(uname -m) == aarch64 ]] || { echo 'ARM64_REQUIRED' >&2; exit 1; }
ROOT="$HOME/juris-local-models/gemma4-e2b"
mkdir -p "$ROOT"
cd "$ROOT"
RUNTIME=llama-b13029-bin-ubuntu-arm64.tar.gz
RUNTIME_SHA=91a291a44947329e556f40a2c2d1f6e2f7153550eeefc8f8766ff3dc13e02587
MODEL=gemma-4-E2B-it-Q4_0.gguf
MODEL_SHA=8e30dff3ac4c8434c49a7036fa15564bdbb6044e42bf04550bf1a096ad7e6a52
MODEL_REV=64ef033dc9f85a88f88e70cceb0a7457366bea64
verify() { printf '%s  %s\n' "$1" "$2" | sha256sum -c -; }
if [[ ! -f "$RUNTIME" ]]; then
    curl -fL --retry 2 --connect-timeout 20 "https://github.com/ggml-org/llama.cpp/releases/download/b13029/$RUNTIME" -o "$RUNTIME.part"
    verify "$RUNTIME_SHA" "$RUNTIME.part"
    mv "$RUNTIME.part" "$RUNTIME"
fi
verify "$RUNTIME_SHA" "$RUNTIME"
mkdir -p runtime-b13029
tar -xzf "$RUNTIME" -C runtime-b13029
SERVER=$(find "$ROOT/runtime-b13029" -name llama-server -print -quit)
[[ -n "$SERVER" && -x "$SERVER" ]] || { echo 'RUNTIME_MISSING' >&2; exit 1; }
"$SERVER" --version
if [[ ! -f "$MODEL" ]]; then
    AVAILABLE=$(df -Pk . | awk 'NR==2 {print $4}')
    [[ "$AVAILABLE" =~ ^[0-9]+$ && "$AVAILABLE" -ge 4194304 ]] || { echo 'FREE_SPACE_REQUIRED_4_GIB' >&2; exit 1; }
    curl -fL --retry 2 --connect-timeout 20 -C - "https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/$MODEL_REV/$MODEL" -o "$MODEL.part"
    verify "$MODEL_SHA" "$MODEL.part"
    mv "$MODEL.part" "$MODEL"
fi
verify "$MODEL_SHA" "$MODEL"
echo 'GEMMA_FILES_VERIFIED'
# No GPU/NPU assumptions, no public network binding, one request slot.
exec "$SERVER" -m "$ROOT/$MODEL" --host 127.0.0.1 --port 8766 -c 1024 -np 1 -t 4 -ngl 0 --flash-attn off
