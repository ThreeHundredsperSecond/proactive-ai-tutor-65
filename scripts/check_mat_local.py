"""Replay CHECK-MAT's published Qwen 2.5 experiment against local llama.cpp."""
import argparse
import asyncio
import csv
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from statistics import mean

import httpx


REVISION = "fad86873037055fa3e88ad9a2bd8b10e3d503bac"
MODES = {
    "without_answer": (False, False),
    "with_answer": (True, False),
    "with_true_solution": (False, True),
}
# Task 16 uses the prompt rubric (2 points), while the upstream aggregate uses 3.
MAX_SCORE = dict(zip(map(str, range(13, 20)), (2, 3, 2, 2, 3, 4, 4), strict=True))


def mode(row):
    if row["use_true_solution"]:
        return "with_true_solution"
    return "with_answer" if row["use_answer"] else "without_answer"


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def metrics(rows, field):
    scored = [row for row in rows if row[field] is not None]
    deltas = [row[field] - row["expected_score"] for row in scored]
    incomplete = [r for r in scored if r["expected_score"] < MAX_SCORE[r["task_id"]]]
    complete = [r for r in scored if r["expected_score"] == MAX_SCORE[r["task_id"]]]
    false_accept = sum(r[field] == MAX_SCORE[r["task_id"]] for r in incomplete)
    false_reject = sum(r[field] != MAX_SCORE[r["task_id"]] for r in complete)
    return {
        "n": len(rows),
        "unscored": len(rows) - len(scored),
        "exact": deltas.count(0),
        "accuracy": deltas.count(0) / len(rows),
        "mae": mean(map(abs, deltas)) if deltas else None,
        "quality": 1 - mean(abs(d) / MAX_SCORE[r["task_id"]]
                            for d, r in zip(deltas, scored, strict=True)) if deltas else None,
        "overgraded": sum(d > 0 for d in deltas),
        "undergraded": sum(d < 0 for d in deltas),
        "false_accept": false_accept,
        "incomplete_scored": len(incomplete),
        "false_accept_rate": false_accept / len(incomplete) if incomplete else None,
        "false_reject": false_reject,
        "complete_scored": len(complete),
        "false_reject_rate": false_reject / len(complete) if complete else None,
    }


def report(out, records, model_key="qwen4"):
    grouped = {}
    for label in MODES:
        rows = [r for r in records if r["mode"] == label]
        if not rows:
            continue
        by_task = {
            task: {model_key: metrics(group, "score"), "qwen25": metrics(group, "baseline_score")}
            for task in MAX_SCORE if (group := [r for r in rows if r["task_id"] == task])
        }
        grouped[label] = {
            model_key: metrics(rows, "score"),
            "qwen25": metrics(rows, "baseline_score"),
            "by_task": by_task,
        }
    save(out / "summary.json", grouped)
    if records:
        with (out / "scores.csv").open("w", newline="", encoding="utf-8") as file:
            fields = ["solution_id", "task_id", "mode", "expected_score", "score",
                      "baseline_score", "evaluation_time", "finish_reason"]
            writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)


class LocalClient:
    def __init__(self, http):
        self.http = http
        self.response = None

    async def chat_completion(self, model, messages, temperature, max_tokens, extra_body):
        response = await self.http.post("/v1/chat/completions", json={
            "model": model, "messages": messages, "temperature": temperature,
            "top_p": 1.0, "max_tokens": max_tokens, "cache_prompt": False,
            "top_k": 0, "min_p": 0, "chat_template_kwargs": {"enable_thinking": False},
            **extra_body,
        })
        if response.is_error:
            raise RuntimeError(f"Local API {response.status_code}: {response.text[:400]}")
        self.response = response.json()
        return self.response


async def run(args):
    source, out = args.upstream.resolve(), args.output.resolve()
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise ValueError(f"Expected upstream {REVISION}, got {revision}")
    baseline_dir = source / "model_results/qwen-2.5-vl-32b"
    baseline = {}
    for path in baseline_dir.glob("benchmark*.json"):
        if not path.stem.endswith("_analysis"):
            for row in json.loads(path.read_bytes()):
                key = (row["solution_id"], mode(row))
                if key in baseline:
                    raise ValueError(f"Duplicate published score: {key}")
                baseline[key] = row
    sys.path.insert(0, str(source / "dataset_benchmark"))
    from benchmark_models import ModelBenchmark, PromptGenerator, load_from_disk

    logging.disable(logging.INFO)
    os.chdir(source)
    dataset = list(load_from_disk("dataset_benchmark_hf_updated"))
    if len(dataset) != 122 or len(baseline) != 366:
        raise ValueError("Unexpected benchmark size")
    for row in dataset:
        for label in MODES:
            key = row["solution_id"], label
            image_paths = row["images_" + label]
            if (baseline[key]["expected_score"] != row["score"] or not image_paths
                    or not all(Path(p).is_file() for p in image_paths)):
                raise ValueError(f"Dataset does not match published scores: {key}")
    # Validate that the bundled baseline is the one summarized in the paper.
    for label, accuracy in zip(MODES, (31.15, 30.33, 43.44), strict=True):
        rows = [r for r in baseline.values() if mode(r) == label]
        if round(100 * metrics(rows, "score")["accuracy"], 2) != accuracy:
            raise ValueError(f"Published baseline does not reproduce {label}")

    out.mkdir(parents=True, exist_ok=True)
    (out / "responses").mkdir(exist_ok=True)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:18094", timeout=600, trust_env=False) as http:
        props = (await http.get("/props")).raise_for_status().json()
        if not props.get("modalities", {}).get("vision"):
            raise RuntimeError("Enable vision on the local server")
        model = (await http.get("/v1/models")).raise_for_status().json()["data"][0]["id"]
        manifest = {
            "upstream": revision, "model": model, "server": props["build_info"],
            "context": props["default_generation_settings"]["n_ctx"],
            "temperature": 0.7, "top_p": 1.0, "max_tokens": 10000,
            "top_k": 0, "min_p": 0, "enable_thinking": False,
            "task": args.task, "modes": args.mode, "limit": args.limit,
        }
        path = out / "manifest.json"
        if path.exists() and json.loads(path.read_bytes()) != manifest:
            raise ValueError("Run settings changed. Use a new output directory.")
        save(path, manifest)

        # Reuse the author's evaluator and swap only the API transport.
        benchmark = ModelBenchmark.__new__(ModelBenchmark)
        benchmark.client = LocalClient(http)
        benchmark.prompt_generator = PromptGenerator()
        benchmark.max_retries, benchmark.initial_delay, benchmark.max_delay = 2, 5, 15
        selected = [row for row in dataset if args.task is None or row["task_id"] == args.task][:args.limit]
        jobs = [(row, label) for label in args.mode for row in selected]
        records = []
        for index, (row, label) in enumerate(jobs, 1):
            key = row["solution_id"]
            target = out / "responses" / f"{key}-{label}.json"
            if target.exists():
                records.append(json.loads(target.read_bytes()))
                continue
            use_answer, use_true_solution = MODES[label]
            print(f"[{index}/{len(jobs)}] {label} {key}", flush=True)
            result = await benchmark.evaluate_solution(row, model, use_answer=use_answer,
                                                       use_true_solution=use_true_solution)
            if result.get("error"):
                raise RuntimeError(f"{label} {key}: {result['error']}")
            choice = benchmark.client.response["choices"][0]
            result.update(mode=label, baseline_score=baseline[key, label]["score"],
                          finish_reason=choice.get("finish_reason"), response=benchmark.client.response)
            save(target, result)
            records.append(result)
            report(out, records)
            print(f"  expert={row['score']} qwen25={result['baseline_score']} "
                  f"qwen4={result['score']} {result['evaluation_time']:.1f}s", flush=True)
        report(out, records)
        print(f"Complete: {len(records)} evaluations -> {out / 'summary.json'}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--task", choices=MAX_SCORE)
    parser.add_argument("--mode", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--limit", type=int)
    asyncio.run(run(parser.parse_args()))
