#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
python_bin="${CP4_PYTHON:-python3}"
"$python_bin" -m pytest -q app/diagnosis/tests tests/api
if [[ -z "${QWEN_BASE_URL:-}" ]]; then
    url=http://127.0.0.1:18094/health
    if ! curl -s --max-time 2 "$url" >/dev/null && ! tmux has-session -t cp4-qwen 2>/dev/null; then
        tmux new-session -d -s cp4-qwen 'bash app/diagnosis/stand/serve.sh >/tmp/cp4-qwen.log 2>&1'
    fi
    for _ in {1..90}; do
        curl -fs --max-time 2 "$url" >/dev/null && break
        sleep 2
    done
    curl -fs --max-time 2 "$url" >/dev/null || { echo "Проверь /tmp/cp4-qwen.log"; exit 1; }
fi
"$python_bin" -m app.diagnosis.stand.demo
