"""Evaluate prepared FIPI pairs through a local OpenAI-compatible server."""
import argparse
import base64
import hashlib
import io
import json
import time
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from checkpoint3_fipi_noise import OUT, merge
from checkpoint3_local_qwen import DATA, api, digest, encode, lines, rows, save


INSTRUCTION = (
    "Проверь решение школьника. Прими его, если оно полностью верно. Иначе укажи номер первого "
    "неверного шага (нумерация с 1) и ID действия, с которым связана эта ошибка, из каталога. "
    "Если подходящего действия нет или его нельзя определить, используй null. "
    "Верни только JSON: accept (boolean), first_error (число или null), skill (строка или null). "
    "Если решение полностью верно, оба остальных поля равны null."
)
SETTINGS = {"temperature": 0, "max_tokens": 400, "cache_prompt": False,
            "response_format": {"type": "json_object"},
            "chat_template_kwargs": {"enable_thinking": False}}


def image_parts(archive, paths):
    from PIL import Image

    parts = []
    for path in paths:
        with Image.open(io.BytesIO(archive.read("source-data/" + path))) as image:
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, format="PNG")
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}})
    return parts


def request_for(pair, variant, catalog, pictures, model):
    prompt = {"condition": pair["condition"],
              "steps": [{"number": i, "work": step} for i, step in enumerate(pair[variant], 1)],
              "catalog": catalog}
    return {"model": model, "messages": [
        {"role": "system", "content": INSTRUCTION},
        {"role": "user", "content": [{"type": "text", "text": encode(prompt)}, *pictures]},
    ], **SETTINGS}


def output_fields(text, steps):
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or type(value.get("accept")) is not bool:
        return None
    if not {"accept", "first_error", "skill"} <= value.keys():
        return None
    error, skill = value["first_error"], value["skill"]
    if value["accept"]:
        return value if error is None and skill is None else None
    if error is not None and (type(error) is not int or not 1 <= error <= steps):
        return None
    if skill is not None and not isinstance(skill, str):
        return None
    return value


def evaluate(out, endpoint, model, pairs, catalog):
    props = api(endpoint, "/props")
    if any(p["has_images"] for p in pairs) and not props.get("modalities", {}).get("vision"):
        raise SystemExit("The local Qwen server must have vision enabled for the FIPI diagrams.")
    if not model:
        model = api(endpoint, "/v1/models")["data"][0]["id"]
    manifest = {"model": model, "endpoint": endpoint, "build": props.get("build_info"),
                "context": props.get("default_generation_settings", {}).get("n_ctx"),
                "instruction": INSTRUCTION, "settings": SETTINGS,
                "pairs_sha256": digest((out / "pairs.jsonl").read_bytes()),
                "catalog_sha256": digest(encode(catalog).encode("utf-8"))}
    manifest_path = out / "evaluation-manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_bytes()) != manifest:
        raise SystemExit("Saved evaluation configuration differs. Use a separate run folder.")
    save(manifest_path, encode(manifest))
    replies = out / "evaluation"
    replies.mkdir(exist_ok=True)
    order = [(pair, variant) for i, pair in enumerate(pairs)
             for variant in (("original", "corrupted") if i % 2 == 0 else ("corrupted", "original"))]
    with zipfile.ZipFile(DATA / "retrieval-study-results.zip") as archive:
        assets = {r["task_id"].casefold(): r.get("assets", []) for r in map(
            json.loads, archive.read("source-data/tasks.jsonl").splitlines())}
        for i, (pair, variant) in enumerate(order, 1):
            task = pair["task_id"]
            path = replies / f"{task}-{variant}.json"
            if path.exists():
                print(f"[{i}/{len(order)}] {task} {variant} saved", flush=True)
                continue
            paths = assets.get(task.casefold(), [])
            if pair["has_images"] and not paths:
                raise ValueError(f"No diagram in EDA archive for {task}")
            request = request_for(pair, variant, catalog, image_parts(archive, paths), model)
            print(f"[{i}/{len(order)}] {task} {variant} generating...", flush=True)
            start = time.monotonic()
            response = api(endpoint, "/v1/chat/completions", request)
            reply = response["choices"][0]["message"]["content"]
            fields = output_fields(reply, len(pair[variant]))
            save(path, encode({"task_id": task, "variant": variant, "seconds": time.monotonic() - start,
                               "prediction": fields, "raw_response": response, "assets": paths,
                               "request_sha256": hashlib.sha256(encode(request).encode("utf-8")).hexdigest()}))


def score(out, pairs):
    counts = Counter()
    details = []
    for pair in pairs:
        task = pair["task_id"]
        paths = {v: out / "evaluation" / f"{task}-{v}.json" for v in ("original", "corrupted")}
        if not all(path.exists() for path in paths.values()):
            continue
        a, b = [json.loads(p.read_bytes())["prediction"] for p in paths.values()]
        counts["pairs"] += 1
        counts["invalid_original"] += a is None
        counts["invalid_corrupted"] += b is None
        a, b = a or {}, b or {}
        accepted = a.get("accept") is True
        false_reject = a.get("accept") is False
        false_accept = b.get("accept") is True
        step = b.get("accept") is False and b.get("first_error") == pair["first_error"]
        skill = b.get("accept") is False and b.get("skill") == pair["skill"]
        strict_pair = accepted and step and skill
        flags = {"false_accept": false_accept, "false_reject": false_reject,
                 "exact_step": step, "exact_skill": skill, "strict_pair": strict_pair}
        counts.update({key: int(value) for key, value in flags.items()})
        details.append({"task_id": task, "has_images": pair["has_images"],
                        "expected_step": pair["first_error"], "expected_skill": pair["skill"],
                        "original": a, "corrupted": b, **flags})
    n = counts["pairs"]
    report = {"counts": dict(counts), "expected_pairs": len(pairs), "rates": {
        key: counts[key] / n if n else None for key in
        ("false_accept", "false_reject", "exact_step", "exact_skill", "strict_pair")
    }}
    save(out / "pair-scores.jsonl", lines(details))
    save(out / "evaluation-summary.json", encode(report))
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--endpoint", default="http://127.0.0.1:18094")
    parser.add_argument("--model")
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()
    if args.score_only:
        score(args.out, rows(args.out / "pairs.jsonl"))
        return
    if urlparse(args.endpoint).hostname not in ("localhost", "127.0.0.1", "::1"):
        parser.error("Use a local model endpoint")
    merge(args.out)
    coverage = json.loads((args.out / "coverage.json").read_bytes())
    if coverage["missing"]:
        raise SystemExit(f"Luna generation still pending for {len(coverage['missing'])} tasks.")
    pairs = rows(args.out / "pairs.jsonl")
    if not pairs:
        raise SystemExit("No usable pairs.")
    catalog = {key: name for item in rows(args.out / "inputs.jsonl") for key, name in item["skills"].items()}
    evaluate(args.out, args.endpoint, args.model, pairs, catalog)
    score(args.out, pairs)


if __name__ == "__main__":
    main()
