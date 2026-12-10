"""Prepare and verify the full-pool FIPI error-generation batches."""
import argparse
import csv
import hashlib
import html
import json
import random
import re
import subprocess
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from checkpoint3_local_qwen import DATA, ROOT, encode, lines, rows, save


OUT = ROOT / "results/checkpoint-3/fipi-noise"
CARD_SET = ROOT / "data/annotation/analyses"
DIRECTORIES = (
    "2026-11-09-fipi-checkpoint-250-v1",
    "2026-11-10-bogdan108-checkpoint-300-v1",
)
MODEL = "gpt-6-luna"
SEED = 321215
PROMPT = ROOT / "notebooks/checkpoint-3/FIPI-NOISE-PROMPT.txt"
ERROR_CUE = re.compile(
    r"\bошибочно\b|\bпо ошибке\b"
    r"|(?:я\s+)?(?:допустил[аи]?|сделал[аи]?)\s+ошибку|(?:намеренн[а-я]*|синтетическ[а-я]*)\s+ошибк",
    re.IGNORECASE,
)


def unpack_card(path):
    source = path.read_text(encoding="utf-8")
    blocks = []
    for block in re.findall(r"<pre[^>]*>(.*?)</pre>", source, re.S):
        try:
            blocks.append(json.loads(html.unescape(block)))
        except ValueError:
            continue
    author = next((b for b in blocks if isinstance(b, dict) and "steps" in b), None)
    if author:
        steps = author["steps"]
        methods = author["methods"]
    else:
        table = source.split("<h2>Шаги</h2>", 1)[1].split("</table>", 1)[0]
        steps = []
        for values in re.findall(r"<tr>(.*?)</tr>", table, re.S):
            cells = [html.unescape(c) for c in re.findall(r"<td>(.*?)</td>", values, re.S)]
            if not cells:
                continue
            step, action, result, kcs = cells
            steps.append({"id": step.split(" · ")[0], "action": action,
                          "result": result, "kc_ids": kcs.split(", ")})
        methods = next(b for b in blocks if isinstance(b, list) and b and "step_ids" in b[0])

    mappings = defaultdict(set)
    for block in blocks:
        if isinstance(block, dict):
            entries = block.get("decisions", [block])
        elif isinstance(block, list):
            entries = block
        else:
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            local = entry.get("local_kc_id") or entry.get("local_id")
            catalog = entry.get("catalog_kc_id") or entry.get("canonical_id")
            if local and catalog:
                mappings[local].add(catalog)
    return steps, methods, mappings


def prepare(out):
    with zipfile.ZipFile(DATA / "retrieval-study-results.zip") as archive:
        pool = json.loads(archive.read("source-data/split.json"))["candidate_ids"]
        tasks = {r["task_id"].casefold(): r for r in map(json.loads, archive.read("source-data/tasks.jsonl").splitlines())}
    labels = defaultdict(dict)
    with (DATA / "task-topic-kc-312.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if row["catalog_kc_id"]:
                labels[row["task_id"].casefold()][row["catalog_kc_id"]] = row["kc_name"]
    cards = defaultdict(list)
    for directory in DIRECTORIES:
        for path in sorted((CARD_SET / directory / "cards").glob("*.html")):
            cards[path.stem.casefold()].append(path)
    sources, excluded = [], []
    for task_id in pool:
        key = task_id.casefold()
        if key not in labels:
            continue
        variants = []
        for path in cards[key]:
            steps, methods, mappings = unpack_card(path)
            for method in methods:
                by_id = {s["id"]: s for s in steps}
                route = [by_id[i] for i in method["step_ids"]]
                for position, step in enumerate(route):
                    linked = set().union(*(mappings[k] for k in step["kc_ids"])) & labels[key].keys()
                    if linked and step["result"].strip():
                        variants.append((path, route, position, linked))
        if not variants:
            excluded.append({"task_id": task_id, "reason": "no_card" if not cards[key] else "no_linked_step"})
            continue
        rng = random.Random(f"{SEED}:{key}")
        path, route, position, linked = rng.choice(variants)
        task = tasks[key]
        sources.append({"task_id": task_id, "source_card": path.relative_to(ROOT).as_posix(),
                        "condition": task["condition_text"], "has_images": task["has_images"],
                        "steps": [{"id": s["id"], "action": s["action"], "result": s["result"]} for s in route],
                        "first_error": position + 1,
                        "skills": {k: labels[key][k] for k in sorted(linked)}})
    assert len(sources) + len(excluded) == 215
    save(out / "inputs.jsonl", lines(sources))
    for shard in range(3):
        save(out / f"inputs-{shard + 1}.jsonl", lines(sources[shard::3]))
    save(out / "source-exclusions.jsonl", lines(excluded))
    save(out / "manifest.json", encode({"commit": subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
        "seed": SEED, "model": MODEL, "reasoning_effort": "medium", "pool": 215,
        "eligible": len(sources), "excluded": dict(Counter(r["reason"] for r in excluded)),
        "prompt": PROMPT.relative_to(ROOT).as_posix(),
        "prompt_sha256": hashlib.sha256(PROMPT.read_bytes()).hexdigest(),
        "inputs_sha256": hashlib.sha256((out / "inputs.jsonl").read_bytes()).hexdigest(),
        "agent_shards": {"1": "fipi_luna_1", "1-tail": "fipi_luna_2",
                         "2": "fipi_luna_2", "3": "fipi_luna_3"}}))
    print(f"Prepared {len(sources)}/215. Excluded: {dict(Counter(r['reason'] for r in excluded))}")


def merge(out):
    inputs = {r["task_id"]: r for r in rows(out / "inputs.jsonl")}
    pairs, rejections = [], []
    seen = set()
    for shard, input_shard in (("1", 1), ("1-tail", 1), ("2", 2), ("3", 3)):
        requested = {r["task_id"] for r in rows(out / f"inputs-{input_shard}.jsonl")}
        path = out / f"luna-{shard}.jsonl"
        if not path.exists():
            continue
        for reply in rows(path):
            task = reply["task_id"]
            if task not in requested or task in seen:
                raise ValueError(f"Unexpected or duplicate task {task} in shard {shard}")
            seen.add(task)
            item = inputs[task]
            if reply["status"] == "skip":
                rejections.append(reply)
                continue
            if reply["status"] != "ok":
                raise ValueError(f"Unknown status for {task}")
            at = item["first_error"] - 1
            suffix = reply["suffix"]
            if (not suffix or len(suffix) > len(item["steps"]) - at
                    or any(not isinstance(s, str) or not s.strip() for s in suffix)
                    or suffix[0].strip() == item["steps"][at]["result"].strip()
                    or reply["skill"] not in item["skills"]
                    or not reply["mistake"].strip()):
                rejections.append({"task_id": task, "status": "skip", "reason": "invalid_generated_record"})
                continue
            if any(ERROR_CUE.search(s) for s in suffix):
                rejections.append({"task_id": task, "status": "skip", "reason": "visible_error_cue"})
                continue
            original = [s["result"] for s in item["steps"]]
            pairs.append({"task_id": task, "condition": item["condition"],
                          "source_card": item["source_card"], "has_images": item["has_images"],
                          "original": original, "corrupted": original[:at] + suffix,
                          "first_error": at + 1, "skill": reply["skill"],
                          "mistake": reply["mistake"], "model": MODEL, "agent_shard": shard})
    save(out / "pairs.jsonl", lines(pairs))
    save(out / "generation-exclusions.jsonl", lines(rejections))
    report = {"eligible": len(inputs), "replies": len(seen), "pairs": len(pairs),
              "excluded_by_generator_or_format": len(rejections), "missing": sorted(inputs.keys() - seen),
              "by_skill": dict(Counter(r["skill"] for r in pairs))}
    save(out / "coverage.json", encode(report))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "merge"))
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    (prepare if args.stage == "prepare" else merge)(args.out)
