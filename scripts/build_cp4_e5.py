"""Run from repository root with the E5 environment. Read the catalog from stdin."""

import argparse
import json
import sys
import time
from pathlib import Path

import torch
from transformers import AutoModel, AutoTokenizer

parser = argparse.ArgumentParser()
parser.add_argument("--device", choices=["cpu", "cuda"], required=True)
parser.add_argument("--offline", action="store_true")
parser.add_argument("--output", type=Path, default=Path("app/services/e5.json"))
args = parser.parse_args()
data = json.load(sys.stdin)
kwargs = {"revision": data["revision"], "local_files_only": args.offline}
tokenizer = AutoTokenizer.from_pretrained(data["model"], **kwargs)
model = AutoModel.from_pretrained(data["model"], **kwargs).eval()
if args.device == "cuda":
    model.half()
model.to(args.device)
texts = {}
for row in data["tasks"]:
    for prefix in ("query", "passage"):
        texts[prefix + "/" + row["id"]] = prefix + ": " + row["condition"]
for key, label in data["skills"].items():
    texts["skill/" + key] = "query: " + label

vectors = {}
start = time.perf_counter()
with torch.inference_mode():
    for key, text in texts.items():
        inputs = tokenizer(
            text, return_tensors="pt", truncation=True, max_length=512
        ).to(args.device)
        hidden = model(**inputs).last_hidden_state.float()
        pooled = hidden.mean(dim=1)  # single text, no padding
        vector = torch.nn.functional.normalize(pooled, dim=1)[0].cpu().tolist()
        vectors[key] = [round(x, 7) for x in vector]
data["vectors"] = vectors
tmp = args.output.with_suffix(".tmp")
tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
tmp.replace(args.output)
print(
    len(vectors),
    "vectors on",
    model.device,
    "seconds",
    round(time.perf_counter() - start, 3),
)
if args.device == "cuda":
    print(
        torch.cuda.get_device_name(),
        "peak MiB",
        torch.cuda.max_memory_allocated() // 2**20,
    )
