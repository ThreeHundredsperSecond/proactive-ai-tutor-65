"""Оценка рекомендаций судьями и доверительные интервалы.

Запуск из корня репозитория, модели не нужны, ответы судей сохранены.

    PYTHONPATH=. uv run --locked python scripts/eval_cp4_judges.py

С ключом --prepare скрипт заново собирает judge-questions.json и judge-keys.json.
После этого ответы судей в judge-answers.json нужно собрать заново.
"""

import csv
import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.services.practice_catalog import CATALOG, SKILLS, Card, manifest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "research/checkpoint-4/practice"
SEED = 42
RESAMPLES = 10_000
VARIANTS = {
    "service": "сервис, условие и навык внутри фильтра",
    "condition_in_filter": "только условие внутри фильтра",
    "condition_no_filter": "только условие без фильтра",
}

Case = dict[str, str]


class Answer(BaseModel):
    model_config = ConfigDict(strict=True)
    n: int
    score: Literal[0, 1, 2]


def load_cases() -> tuple[dict[str, Card], list[Case]]:
    cards = {c["id"]: c for c in manifest()}
    with (DATA / "cases.csv").open(encoding="utf-8", newline="") as f:
        return cards, [r for r in csv.DictReader(f) if r["skill"]]


def key(source: str, skill: str, candidate: str) -> str:
    return f"{source}|{skill}|{candidate}"


def controls(cards: dict[str, Card], cases: list[Case]) -> list[str]:
    """Заведомо чужие задачи, по ним видно, что судья не ставит всем высокий балл."""
    rng = random.Random(SEED)
    out = []
    for r in rng.sample(cases, 10):
        topic = cards[r["source"]]["topic"]
        pool = [
            k
            for k, c in cards.items()
            if c["topic"] != topic and r["skill"] not in c["skills"]
        ]
        out.append(key(r["source"], r["skill"], rng.choice(pool)))
    return out


def prepare() -> None:
    cards, cases = load_cases()
    extra = controls(cards, cases)
    keys = {key(r["source"], r["skill"], r[v]) for r in cases for v in VARIANTS if r[v]}
    order = sorted(keys | set(extra))
    random.Random(SEED).shuffle(order)
    questions = []
    for i, k in enumerate(order, 1):
        source, skill, candidate = k.split("|")
        a, b = CATALOG[source][1], CATALOG[candidate][1]
        questions.append(
            {
                "n": i,
                "solved_task": a.condition,
                "solved_steps": [s.result for s in a.steps],
                "error_steps": [
                    j for j, s in enumerate(a.steps, 1) if s.skill_id == skill
                ],
                "skill": SKILLS[skill],
                "next_task": b.condition,
                "next_steps": [s.result for s in b.steps],
            }
        )
    for name, value in (("judge-questions", questions), ("judge-keys", order)):
        text = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
        (DATA / f"{name}.json").write_text(text, encoding="utf-8")
    print("вопросов", len(order), "из них контрольных", len(extra))


def interval(values: list[float], groups: list[str]) -> str:
    """Среднее и 95% интервал. Выбираем с возвращением семейства, а не случаи."""
    by_group = defaultdict(list)
    for group, v in zip(groups, values, strict=True):
        by_group[group].append(v)
    names = sorted(by_group)
    rng = random.Random(SEED)
    means = []
    for _ in range(RESAMPLES):
        sample = [v for g in rng.choices(names, k=len(names)) for v in by_group[g]]
        means.append(sum(sample) / len(sample))
    means.sort()
    low, high = means[int(0.025 * RESAMPLES)], means[int(0.975 * RESAMPLES) - 1]
    mean = 100 * sum(values) / len(values)
    return f"{mean:.0f}%, от {100 * low:.0f}% до {100 * high:.0f}%"


def read_scores(folder: Path) -> tuple[list[str], dict[str, dict[str, int]]]:
    keys = json.loads((folder / "judge-keys.json").read_text(encoding="utf-8"))
    saved = (folder / "judge-answers.json").read_bytes()
    answers = TypeAdapter(dict[str, list[Answer]]).validate_json(saved)
    scores = {}
    for judge, rows in answers.items():
        by_number = {row.n: row.score for row in rows}
        assert sorted(by_number) == list(range(1, len(keys) + 1)), judge
        scores[judge] = {k: by_number[i] for i, k in enumerate(keys, 1)}
    return keys, scores


def print_good(good: dict[str, list[float]], groups: list[str]) -> None:
    for v, title in VARIANTS.items():
        count = int(sum(good[v]))
        print(f"  хорошая задача, {title}: {count}, {interval(good[v], groups)}")
    for v in ("condition_in_filter", "condition_no_filter"):
        diff = [a - b for a, b in zip(good["service"], good[v], strict=True)]
        print(f"  сервис минус «{VARIANTS[v]}»: {interval(diff, groups)}")


def main() -> None:
    cards, cases = load_cases()
    extra = controls(cards, cases)
    groups = [cards[r["source"]]["family"] for r in cases]
    print("случаев", len(cases), "семейств", len(set(groups)))
    print(
        "сервис нашёл задачу:",
        interval([float(bool(r["service"])) for r in cases], groups),
    )
    tagged = [
        float(r["skill"] in cards[r["condition_no_filter"]]["skills"]) for r in cases
    ]
    print("без фильтра метка навыка совпала:", interval(tagged, groups))

    keys, scores = read_scores(DATA)
    for judge, score in scores.items():
        print(f"\n{judge}: контрольные задачи", [score[k] for k in extra])
        good = {
            v: [
                float(bool(r[v]) and score[key(r["source"], r["skill"], r[v])] == 2)
                for r in cases
            ]
            for v in VARIANTS
        }
        print_good(good, groups)

    if len(scores) == 2:
        a, b = scores.values()
        n = len(keys)
        same = sum(a[k] == b[k] for k in keys) / n
        chance = sum(
            sum(a[k] == s for k in keys) * sum(b[k] == s for k in keys) / n**2
            for s in (0, 1, 2)
        )
        kappa = (same - chance) / (1 - chance)
        print(f"\nсудьи согласны: {100 * same:.0f}%, каппа {kappa:.2f}")


if __name__ == "__main__":
    if "--prepare" in sys.argv:
        prepare()
    else:
        main()
