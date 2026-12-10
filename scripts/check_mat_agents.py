"""Export CHECK-MAT messages for vision agents and score their original replies."""
import argparse
import base64
import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from check_mat_local import MAX_SCORE, MODES, REVISION, metrics, mode, report, save


class Captured(BaseException):
    def __init__(self, messages):
        self.messages = messages


class CaptureClient:
    async def chat_completion(self, *, messages, **kwargs):
        raise Captured(messages)


def export_job(folder, messages):
    folder.mkdir(parents=True, exist_ok=True)
    for message in messages:
        if not isinstance(message["content"], list):
            continue
        for index, part in enumerate(message["content"]):
            if part["type"] == "image_url":
                header, data = part["image_url"]["url"].split(",", 1)
                extension = header.split(";")[0].split("/")[-1]
                if extension not in ("jpeg", "png", "webp"):
                    raise ValueError(f"Unexpected image format {extension}")
                name = f"image-{index:02}.{extension}"
                (folder / name).write_bytes(base64.b64decode(data))
                part["image_url"]["url"] = name
    save(folder / "messages.json", messages)


def prepare(args, upstream, output):
    from benchmark_models import ModelBenchmark, PromptGenerator, load_from_disk

    evaluator = ModelBenchmark.__new__(ModelBenchmark)
    evaluator.client = CaptureClient()
    evaluator.prompt_generator = PromptGenerator()
    evaluator.max_retries, evaluator.initial_delay, evaluator.max_delay = 0, 0, 0
    baseline = {}
    for path in (upstream / "model_results/qwen-2.5-vl-32b").glob("benchmark*.json"):
        if not path.stem.endswith("_analysis"):
            for record in json.loads(path.read_bytes()):
                baseline[record["solution_id"], mode(record)] = record["score"]
    answers = []
    dataset = load_from_disk("dataset_benchmark_hf_updated")
    for row in dataset:
        if args.solution and row["solution_id"] not in args.solution:
            continue
        if args.task and row["task_id"] != args.task:
            continue
        for label in args.mode:
            job = f"{row['solution_id']}-{label}"
            with_answer, with_true_solution = MODES[label]
            call = evaluator.evaluate_solution(row, "gpt-6-luna", use_answer=with_answer,
                                               use_true_solution=with_true_solution)
            try:
                # The capture transport raises before any asynchronous I/O.
                call.send(None)
            except Captured as capture:
                export_job(output / "jobs" / job, capture.messages)
            except StopIteration as failure:
                raise ValueError(f"No messages captured for {job}: {failure.value}") from failure
            else:
                raise ValueError(f"Unexpected asynchronous operation for {job}")
            finally:
                call.close()
            answers.append({"job": job, "solution_id": row["solution_id"], "task_id": row["task_id"],
                            "mode": label, "expected_score": row["score"],
                            "baseline_score": baseline[row["solution_id"], label]})
    if not answers:
        raise ValueError("No matching CHECK-MAT records")
    save(output / "answer-key.json", answers)
    files = [path for row in answers for path in (output / "jobs" / row["job"]).iterdir()
             if path.name == "messages.json" or path.name.startswith("image-")]
    save(output / "manifest.json", {"upstream": REVISION, "model": "gpt-6-luna",
         "modes": args.mode, "task": args.task, "solutions": args.solution,
         "files_sha256": {path.relative_to(output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in sorted(files)}})
    print(f"Prepared {len(answers)} jobs from {REVISION}")


def score(output):
    from benchmark_models import extract_score_from_text

    records = []
    answer_key = json.loads((output / "answer-key.json").read_bytes())
    for row in answer_key:
        reply_path = output / "jobs" / row["job"] / "reply.txt"
        if not reply_path.is_file():
            continue
        reply = reply_path.read_text(encoding="utf-8-sig")
        if not reply.strip():
            continue
        prediction = extract_score_from_text(reply, task_type=f"task_{row['task_id']}")
        records.append({**row, "score": prediction})
    report(output, records, model_key="gpt-6-luna")
    local_scores = output.parent / "qwen4" / "scores.csv"
    if local_scores.is_file():
        with local_scores.open(encoding="utf-8", newline="") as file:
            local = {(r["solution_id"], r["mode"]): r for r in csv.DictReader(file)}
        comparable = []
        for row in records:
            match = local.get((row["solution_id"], row["mode"]))
            if not match or match["score"] in ("", None):
                continue
            if int(match["expected_score"]) != row["expected_score"]:
                raise ValueError(f"Different gold score for {row['job']}")
            comparable.append({**row, "qwen4_score": int(match["score"])})
        save(output / "matched-comparison.json", {
            label: {model: metrics(group, field) for model, field in (
                ("gpt-6-luna", "score"), ("qwen4", "qwen4_score"), ("qwen25", "baseline_score"))}
            for label in MODES if (group := [r for r in comparable if r["mode"] == label])
        })
    print(f"Scored {len(records)}/{len(answer_key)} agent replies.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "score"))
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--solution", nargs="+")
    parser.add_argument("--task", choices=MAX_SCORE)
    parser.add_argument("--mode", nargs="+", choices=MODES, default=list(MODES))
    args = parser.parse_args()
    upstream, output = args.upstream.resolve(), args.output.resolve()
    revision = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise ValueError(f"Expected upstream {REVISION}, got {revision}")
    sys.path.insert(0, str(upstream / "dataset_benchmark"))
    os.chdir(upstream)
    if args.stage == "prepare":
        prepare(args, upstream, output)
    else:
        score(output)


if __name__ == "__main__":
    main()
