#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
exec "${CP4_PYTHON:-python3}" -m app.diagnosis.verify "$@"
