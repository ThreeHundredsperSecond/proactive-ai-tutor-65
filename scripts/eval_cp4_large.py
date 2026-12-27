"""Тот же подбор на всей пригодной разметке ФИПИ, а не только на каталоге сервиса.

Запуск из корня репозитория, нужен lxml:

    PYTHONPATH=. python scripts/eval_cp4_large.py report

Чтобы пересчитать всё с начала, нужны ещё torch и transformers:

    PYTHONPATH=. python scripts/eval_cp4_large.py catalog > catalog.json
    python scripts/build_cp4_e5.py --device cpu --output vectors.json < catalog.json
    PYTHONPATH=. python scripts/eval_cp4_large.py rank vectors.json
    PYTHONPATH=. python scripts/eval_cp4_large.py prepare
"""

import csv
import json
import math
import random
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eval_cp4_judges import SEED, VARIANTS, interval
from lxml import html

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data/annotation/runs"
BANK = ROOT / "data/fipi/2026-10-31-profile/tasks"
GROUPS = ROOT / "data/annotation/analyses/2026-11-09-domain-quality-v1"
OUT = ROOT / "research/checkpoint-4/practice/large"
NAMES = [
    "2026-11-02-fipi-extension-150",
    "2026-11-07-fipi-team-bogdan108-051-150",
    "2026-11-08-fipi-team-ThreeHundredsperSecond-50",
    "2026-11-09-fipi-team-bogdan108-next-100",
    "2026-11-10-fipi-team-srchakaev-200",
]
JUDGED = 120

Task = dict[str, Any]
Case = dict[str, str]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def text(node: html.HtmlElement) -> str:
    """Условие строкой. Степени, индексы, дроби и корни остаются видны."""
    kids = [text(c) for c in node if isinstance(c.tag, str)]
    if node.tag in ("annotation", "annotation-xml"):
        return ""
    if node.tag == "mfrac" and len(kids) == 2:
        return f"({kids[0]})/({kids[1]})"
    if node.tag == "msup" and len(kids) == 2:
        return f"{kids[0]}^({kids[1]})"
    if node.tag == "msub" and len(kids) == 2:
        return f"{kids[0]}_({kids[1]})"
    if node.tag == "msubsup" and len(kids) == 3:
        return f"{kids[0]}_({kids[1]})^({kids[2]})"
    if node.tag == "mroot" and len(kids) == 2:
        return f"root_({kids[1]})({kids[0]})"
    if node.tag == "msqrt":
        return f"sqrt({''.join(kids)})"
    if node.tag == "mfenced":
        opening, closing = node.get("open", "("), node.get("close", ")")
        return opening + "; ".join(kids) + closing
    out = node.text or ""
    children = [c for c in node if isinstance(c.tag, str)]
    for child, kid in zip(children, kids, strict=True):
        out += kid + (child.tail or "")
    return out


def load() -> tuple[dict[str, Task], dict[str, str]]:
    """Решённые задачи без рисунков, где аудитор подтвердил хотя бы один навык."""
    family = {}
    path = GROUPS / "duplicate-groups.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            for task_id in row["task_ids"].split():
                family[task_id] = row["sha"][:8]
    tasks, skills = {}, {}
    for name in NAMES:
        run = RUNS / name
        active = read(run / "active-attempts.json")
        active = active.get("tasks", active)
        for node in read(run / "catalog-for-auditor.json")["nodes"]:
            skills[node["id"]] = node["name"]
        for path in sorted((run / "raw/author").glob("*.json")):
            task_id = path.stem
            attempt = active.get(task_id, {})
            author = read(run / attempt.get("author", f"raw/author/{path.name}"))
            audit = read(run / attempt.get("auditor", f"raw/auditor/{path.name}"))
            source = read(BANK / path.name)
            if (
                author["solution_status"] != "solved"
                or any(x.get("blocking") for x in audit["decisions"] + audit["issues"])
                or source["assets"]
                or source["source_issues"]
            ):
                continue
            match = {
                d["local_kc_id"]: d["catalog_kc_id"]
                for d in audit["decisions"]
                if d["status"] == "match"
            }
            steps = [
                {
                    "text": f"{s['action']}. Результат: {s['result']}",
                    "skills": [match[k] for k in s["kc_ids"] if k in match],
                }
                for s in author["steps"]
            ]
            found = sorted({k for s in steps for k in s["skills"]})
            if not found:
                continue
            tree = html.fromstring(source["statement_html"])
            tasks[task_id] = {
                "id": task_id,
                "condition": " ".join(text(tree).split()),
                "family": family.get(task_id, task_id),
                "short": any(
                    m["values"] == ["Краткий ответ"] for m in source["metadata"]
                ),
                "skills": found,
                "steps": steps,
            }
    used = {k for t in tasks.values() for k in t["skills"]}
    return tasks, {k: skills[k] for k in sorted(used)}


def catalog() -> None:
    tasks, skills = load()
    s = Settings()
    rows = [{"id": k, "condition": t["condition"]} for k, t in tasks.items()]
    data = {"model": s.e5_model, "revision": s.e5_revision}
    print(json.dumps({**data, "tasks": rows, "skills": skills}, ensure_ascii=False))


def rank(path: str) -> None:
    tasks, _ = load()
    vectors = read(Path(path))["vectors"]

    def dot(a: str, b: str) -> float:
        return math.fsum(x * y for x, y in zip(vectors[a], vectors[b], strict=True))

    def best(pool: list[str], score: Callable[[str], float]) -> str:
        return min(pool, key=lambda k: (-score(k), k), default="")

    rows = []
    for source, task in sorted(tasks.items()):
        pool = [k for k in tasks if tasks[k]["family"] != task["family"]]
        near = {k: dot("query/" + source, "passage/" + k) for k in pool}
        for skill in task["skills"]:
            inside = [k for k in pool if skill in tasks[k]["skills"]]
            # формула как в PracticeSearch.rank
            both = {
                k: (near[k] + dot("skill/" + skill, "passage/" + k)) / 2 for k in inside
            }
            rows.append(
                {
                    "source": source,
                    "skill": skill,
                    "candidates": len(inside),
                    "service": best(inside, both.__getitem__),
                    "condition_in_filter": best(inside, near.__getitem__),
                    "condition_no_filter": best(pool, near.__getitem__),
                }
            )
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "cases.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print("случаев", len(rows), "задач", len(tasks))


def saved_cases() -> list[Case]:
    with (OUT / "cases.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def sample(tasks: dict[str, Task], cases: list[Case]) -> list[Case]:
    """Случайные семейства, из каждого один случайный случай. Случаи независимы."""
    rng = random.Random(SEED)
    families = {}
    for r in cases:
        families.setdefault(tasks[r["source"]]["family"], []).append(r)
    return [rng.choice(families[f]) for f in rng.sample(sorted(families), JUDGED)]


def key(row: Case, candidate: str) -> str:
    return f"{row['source']}|{row['skill']}|{candidate}"


def controls(tasks: dict[str, Task], chosen: list[Case]) -> list[str]:
    """Задачи, у которых с исходной нет ни одного общего навыка."""
    rng = random.Random(SEED + 1)
    out = []
    for r in rng.sample(chosen, 12):
        own = set(tasks[r["source"]]["skills"])
        pool = [k for k in tasks if not own & set(tasks[k]["skills"])]
        out.append(key(r, rng.choice(pool)))
    return out


def prepare() -> None:
    tasks, skills = load()
    chosen = sample(tasks, saved_cases())
    keys = {key(r, r[v]) for r in chosen for v in VARIANTS if r[v]}
    order = sorted(keys | set(controls(tasks, chosen)))
    random.Random(SEED).shuffle(order)
    questions = []
    for i, k in enumerate(order, 1):
        source, skill, candidate = k.split("|")
        a, b = tasks[source], tasks[candidate]
        questions.append(
            {
                "n": i,
                "solved_task": a["condition"],
                "solved_steps": [s["text"] for s in a["steps"]],
                "error_steps": [
                    j for j, s in enumerate(a["steps"], 1) if skill in s["skills"]
                ],
                "skill": skills[skill],
                "next_task": b["condition"],
                "next_steps": [s["text"] for s in b["steps"]],
            }
        )
    for name, value in (("judge-questions", questions), ("judge-keys", order)):
        body = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
        (OUT / f"{name}.json").write_text(body, encoding="utf-8")
    print("случаев", len(chosen), "вопросов", len(order))


def report() -> None:
    tasks, _ = load()
    cases = saved_cases()
    for title, rows in (
        ("вся разметка", cases),
        ("краткий ответ", [r for r in cases if tasks[r["source"]]["short"]]),
    ):
        groups = [tasks[r["source"]]["family"] for r in rows]
        sources = {r["source"] for r in rows}
        print(f"{title}: случаев {len(rows)}, задач {len(sources)},", end=" ")
        print("семейств", len(set(groups)))
        found = [float(bool(r["service"])) for r in rows]
        print("  задача на навык нашлась:", interval(found, groups))
        tag = [
            float(r["skill"] in tasks[r["condition_no_filter"]]["skills"]) for r in rows
        ]
        print("  без фильтра метка совпала:", interval(tag, groups))
    if not (OUT / "judge-answers.json").exists():
        return
    chosen = sample(tasks, cases)
    groups = [tasks[r["source"]]["family"] for r in chosen]
    keys = read(OUT / "judge-keys.json")
    scores = {}
    for judge, answers in read(OUT / "judge-answers.json").items():
        by_number = {a["n"]: a["score"] for a in answers}
        assert sorted(by_number) == list(range(1, len(keys) + 1)), judge
        score = {k: by_number[i] for i, k in enumerate(keys, 1)}
        scores[judge] = score
        print(f"{judge}: контрольные", [score[k] for k in controls(tasks, chosen)])
        good = {
            v: [float(bool(r[v]) and score[key(r, r[v])] == 2) for r in chosen]
            for v in VARIANTS
        }
        for v, title in VARIANTS.items():
            print(f"  хорошая задача, {title}: {interval(good[v], groups)}")
        for v in ("condition_in_filter", "condition_no_filter"):
            diff = [a - b for a, b in zip(good["service"], good[v], strict=True)]
            print(f"  сервис минус «{VARIANTS[v]}»: {interval(diff, groups)}")
    a, b = scores.values()
    same = sum(a[k] == b[k] for k in keys) / len(keys)
    print(f"судьи поставили одинаковую оценку: {100 * same:.0f}%")


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "catalog":
        catalog()
    elif command == "rank":
        rank(sys.argv[2])
    elif command == "prepare":
        prepare()
    else:
        report()
