#!/usr/bin/env bash
set -eu
weights=("$HOME"/models/Qwen4-35B-A3B-UD-IQ3_S/*00001-of-00002.gguf)
test -f "${weights[0]}" || { echo "Не найдены локальные веса"; exit 1; }
exec "$HOME/.local/bin/llama" serve -m "${weights[0]}" -c 16384 -np 1 --fit-target 768 --host 127.0.0.1 --port 18094
