"""Compare skill and source-task queries on the same held-out EDA pairs."""
import csv
import io
import json
import zipfile
from statistics import mean

import numpy as np

from checkpoint3_local_qwen import BASE, DATA, REV, encode_queries, inputs, lines, save


def compare(out, prepare_qwen=False):
    ids, tasks, labels, goals, vectors, hashes = inputs()
    with zipfile.ZipFile(DATA / "retrieval-study-results.zip") as archive:
        sources = json.loads(archive.read("source-data/split.json"))["query_ids"]
        source_texts = json.loads(archive.read("model-inputs.json"))["E5_queries_plain"]
    assert source_texts == ["query: " + tasks[i]["condition_text"] for i in sources]
    canonical = {i.lower(): i for i in sources}
    pairs = set()
    with (DATA / "task-topic-kc-312.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            source = canonical.get(row["task_id"].lower())
            skill = row["catalog_kc_id"].strip()
            if source and skill in goals:
                pairs.add((source, skill))
    assert len(pairs) == 20
    pool = [n for n, i in enumerate(ids) if i in labels]
    assert not set(sources).intersection(ids)
    assert not {tasks[i]["family"] for i in sources}.intersection(tasks[ids[n]]["family"] for n in pool)
    with np.load(io.BytesIO(vectors), allow_pickle=False) as data:
        passages = data["candidates_plain"]
    skill_queries = {s: "query: " + goals[s] for _, s in pairs}
    task_queries = dict(zip(sources, source_texts, strict=True))
    # Keep the original skill-query batch boundaries to reproduce the pilot ranking.
    texts = ["query: " + goal for goal in goals.values()] + source_texts
    embeddings = dict(zip(texts, encode_queries(texts), strict=True))
    rankings = []
    scores = []
    for source, skill in sorted(pairs):
        pair = dict(source_task_id=source, skill=skill)
        score = pair.copy()
        for variant, query in [("goal", skill_queries[skill]), ("task", task_queries[source])]:
            similarity = passages @ embeddings[query]
            order = sorted(pool, key=lambda n: (-float(similarity[n]), ids[n]))[:20]
            cards = [dict(rank=rank, task_id=ids[n], similarity=float(similarity[n]),
                          hit=int(skill in labels[ids[n]])) for rank, n in enumerate(order, 1)]
            rankings.append(dict(**pair, variant=variant, query=query, cards=cards))
            score[variant + "_p5"] = sum(c["hit"] for c in cards[:5]) / 5
            score[variant + "_hits20"] = sum(c["hit"] for c in cards)
        scores.append(score)
    out.mkdir(parents=True, exist_ok=True)
    save(out / "rankings.jsonl", lines(rankings))
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=scores[0])
    writer.writeheader()
    writer.writerows(scores)
    save(out / "pairs.csv", buffer.getvalue())
    report = dict(pairs=len(pairs), sources=len({i for i, _ in pairs}), skills=len(skill_queries),
                  pool=len(pool), e5_revision=REV, input_sha256=hashes)
    for metric in ("p5", "hits20"):
        delta = [r["task_" + metric] - r["goal_" + metric] for r in scores]
        report[metric] = dict(goal=mean(r["goal_" + metric] for r in scores),
                              task=mean(r["task_" + metric] for r in scores),
                              better=sum(d > 0 for d in delta), tied=delta.count(0),
                              worse=sum(d < 0 for d in delta))
    summary = json.dumps(report, indent=2)
    save(out / "summary.json", summary)
    if prepare_qwen:
        items = []
        for ranking in rankings:
            if ranking["variant"] != "task":
                continue
            skill, source = ranking["skill"], ranking["source_task_id"]
            cards = []
            for card in ranking["cards"]:
                task_id = card["task_id"]
                cards.append(dict(id=f"{card['rank']:02}", task=task_id, score=card["similarity"],
                                  condition=tasks[task_id]["condition_text"], steps=tasks[task_id]["steps"]))
            items.append(dict(case_id=f"{source}-{skill}", source_task_id=source, skill=skill,
                              query=goals[skill], search_query=ranking["query"], cards=cards))
        save(out / "candidates.jsonl", lines(items))
        save(out / "labels.jsonl", lines(dict(task=i, skills=sorted(v)) for i,v in sorted(labels.items())))
        save(out / "retrieval.json", summary)
    print(summary)


if __name__ == "__main__":
    compare(BASE / "e5-query-comparison")
