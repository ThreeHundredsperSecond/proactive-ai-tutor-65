#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
"${CP4_PYTHON:-python3}" -c 'import json; from app.services.practice_catalog import manifest,SKILLS; from app.core.config import Settings; s=Settings(); print(json.dumps(dict(model=s.e5_model,revision=s.e5_revision,tasks=manifest(),skills=SKILLS)))' |
    "${E5_PYTHON:-python3}" scripts/build_cp4_e5.py "$@"
