"""Verify the frozen checkpoint results without running either model."""
import csv
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))

import checkpoint3_fipi_evaluate as fipi_evaluate
import checkpoint3_fipi_noise as fipi_noise
import checkpoint3_local_qwen as retrieval
from check_mat_local import MODES, metrics


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def check_mat():
    def load_scores(model):
        rows = read_csv(HERE / "check-mat" / model / "scores.csv")
        for row in rows:
            for key in ("score", "expected_score", "baseline_score"):
                row[key] = int(row[key]) if row[key] else None
        by_id = {(row["solution_id"], row["mode"]): row for row in rows}
        assert len(rows) == len(by_id) == 366
        return by_id

    qwen = load_scores("qwen4")
    luna = load_scores("luna-full")
    assert qwen.keys() == luna.keys()
    comparison = {}
    for mode in MODES:
        records = []
        for key, row in qwen.items():
            if row["mode"] != mode:
                continue
            other = luna[key]
            for field in ("task_id", "expected_score", "baseline_score"):
                assert row[field] == other[field], (key, field)
            records.append({**row, "luna_score": other["score"]})
        assert len(records) == 122
        comparison[mode] = {
            model: metrics(records, field) for model, field in (
                ("gpt-6-luna", "luna_score"), ("qwen4", "score"), ("qwen25", "baseline_score")
            )
        }
    return comparison


def main():
    check_mat_report = check_mat()
    assert check_mat_report == json.loads((HERE / "check-mat/matched-comparison.json").read_bytes())
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        with zipfile.ZipFile(HERE / "retrieval/replay-inputs.zip") as archive:
            archive.extractall(root)
        for name, count in (("task-full", 20), ("goal-full", 32)):
            out = root / name
            retrieval.score(out)
            scores = read_csv(out / "scores.csv")
            assert len(scores) == count * 3
            assert scores == read_csv(HERE / "retrieval" / name / "scores.csv")
            print(name, {
                method: round(mean(float(row["p5"]) for row in scores if row["method"] == method), 6)
                for method in ("E5", "A", "B")
            })

        fipi = HERE / "fipi-synthetic"
        out = root / "fipi"
        with zipfile.ZipFile(fipi / "replay-inputs.zip") as archive:
            archive.extractall(out)
        fipi_noise.merge(out)
        assert (out / "pairs.jsonl").read_bytes() == (fipi / "pairs.jsonl").read_bytes()
        fipi_evaluate.score(out, retrieval.rows(out / "pairs.jsonl"))
        for name in ("coverage.json", "generation-exclusions.jsonl", "pair-scores.jsonl", "evaluation-summary.json"):
            assert (out / name).read_bytes() == (fipi / name).read_bytes(), name
    print("Verified 366 CHECK-MAT comparisons, 52 retrieval queries and 189 FIPI pairs.")


if __name__ == "__main__":
    main()
