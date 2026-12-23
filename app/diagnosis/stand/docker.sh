#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
case "${1:-}" in
    local)
        export LLM_PROVIDER=local YANDEX_API_KEY="" YANDEX_FOLDER_ID="" YANDEX_MODEL=""
        ;;
    yandex) export LLM_PROVIDER=yandex ;;
    down) exec docker compose -f app/diagnosis/stand/compose.yaml down ;;
    *) echo "Usage: bash app/diagnosis/stand/docker.sh local|yandex|down" >&2; exit 2 ;;
esac
env_args=()
if [[ -f .env ]]; then env_args=(--env-file .env); fi
exec docker compose "${env_args[@]}" -f app/diagnosis/stand/compose.yaml up -d --build
