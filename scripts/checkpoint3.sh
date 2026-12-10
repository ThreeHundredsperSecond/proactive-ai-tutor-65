#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
scope=${1:-full}
case "$scope" in pilot|full) ;; *) echo "Use pilot or full"; exit 2;; esac
retrieval=${3:-task}
case "$retrieval" in task|goal) ;; *) echo "Use task or goal"; exit 2;; esac
run="$retrieval-$scope"
session="checkpoint3-$run"
if [[ ${2:-} != worker ]]; then
    if ! tmux has-session -t "=$session" 2>/dev/null; then
        tmux new-session -d -s "$session" -c "$PWD" "bash scripts/checkpoint3.sh $scope worker $retrieval; echo 'Press Enter to close'; read -r"
    fi
    exec tmux attach -t "=$session"
fi
mkdir -p "results/checkpoint-3/$run"
exec > >(tee -a "results/checkpoint-3/$run/progress.log") 2>&1
echo "Checkpoint 3 Р вЂ™Р’В· $scope Р вЂ™Р’В· $(date -Iseconds)"
url=http://127.0.0.1:18094
if ! curl -fsS "$url/health" >/dev/null 2>&1; then
    if ! tmux has-session -t '=checkpoint3-server' 2>/dev/null && ! curl -sS --max-time 2 "$url/health" >/dev/null 2>&1; then
        tmux new-session -d -s checkpoint3-server '"$HOME/.local/bin/llama" serve -m "$HOME"/models/Qwen4-35B-A3B-UD-IQ3_S/*00001-of-00002.gguf -c 16384 -np 1 --fit-target 768 --host 127.0.0.1 --port 18094 >/tmp/checkpoint3-server.log 2>&1'
    fi
    echo "Waiting for Qwen. Server log: /tmp/checkpoint3-server.log"
    for ((i=0;i<180;i++)); do
        if curl -fsS --max-time 2 "$url/health" >/dev/null 2>&1; then break; fi
        sleep 2
    done
    curl -fsS "$url/health" >/dev/null
fi
"${CHECKPOINT_PYTHON:-$HOME/code/gpu-lab/.venv/bin/python}" -u scripts/checkpoint3_local_qwen.py all --retrieval "$retrieval" --scope "$scope" --output "results/checkpoint-3/$run"
echo "Building notebook and plots..."
export CHECKPOINT3_REPORT_RUN="$run"
export WSLENV="${WSLENV:+$WSLENV:}CHECKPOINT3_REPORT_RUN"
python.exe -m jupyter nbconvert --to notebook --execute notebooks/checkpoint-3/results.ipynb --output results.ipynb --output-dir "results/checkpoint-3/$run"
echo "Complete Р вЂ™Р’В· results/checkpoint-3/$run/scores.csv"
