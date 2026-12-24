"""Оценка подбора практики на каталоге сервиса.

Запуск из корня репозитория, модель E5 не нужна, векторы берутся из индекса.

    PYTHONPATH=. uv run --locked python scripts/eval_cp4_practice.py
"""

import csv
import math
from pathlib import Path

from sqlalchemy import create_engine

from app.core.config import Settings
from app.services.practice_catalog import CATALOG, SKILLS
from app.services.retrieval import PracticeSearch

OUT = Path("research/checkpoint-4/practice/cases.csv")

search = PracticeSearch(Settings(), create_engine("sqlite://"))
cards = search.cards
vectors = search.vectors
everything = set(cards)


def dot(a: list[float], b: list[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def others(source_id: str) -> list[str]:
    """Кандидаты без самой задачи и без её семейства, как в сервисе."""
    family = cards[source_id]["family"]
    return [k for k in cards if k != source_id and cards[k]["family"] != family]


def best(candidates: list[str], vector: list[float]) -> str | None:
    """Ближайшая по косинусу карточка, при равенстве меньший ID."""
    ranked = sorted(
        candidates, key=lambda k: (-dot(vector, vectors["passage/" + k]), k)
    )
    return ranked[0] if ranked else None


rows: list[dict[str, str]] = []
for source_id in sorted(cards):
    task = CATALOG[source_id][1]
    query = vectors["query/" + source_id]
    step_skills = sorted({s.skill_id for s in task.steps if s.skill_id})
    for skill in [*step_skills, None]:
        ranked = search.rank(task, skill, everything)
        service = ranked[0][0] if ranked else None
        pool = others(source_id)

        if skill:
            filtered = [k for k in pool if skill in cards[k]["skills"]]
            same_filter = best(filtered, query)
            no_filter = best(pool, query)
            name_only = best(pool, vectors["skill/" + skill])
        else:
            topic = cards[source_id]["topic"]
            filtered = [k for k in pool if cards[k]["topic"] == topic]
            same_filter = no_filter = name_only = None
        rows.append(
            {
                "source": source_id,
                "skill": skill or "",
                "candidates": str(len(filtered)),
                "service": service or "",
                "condition_in_filter": same_filter or "",
                "condition_no_filter": no_filter or "",
                "skill_name_no_filter": name_only or "",
            }
        )

OUT.parent.mkdir(parents=True, exist_ok=True)
with OUT.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)

with_skill = [r for r in rows if r["skill"]]
without = [r for r in rows if not r["skill"]]


def has_skill(task_id: str, skill: str) -> bool:
    return bool(task_id) and skill in cards[task_id]["skills"]


def share(part: int, whole: int) -> str:
    return f"{part} из {whole} ({100 * part / whole:.0f}%)"


n = len(with_skill)
covered = [r for r in with_skill if r["service"]]
print("задач в каталоге", len(cards), "навыков", len(SKILLS))
print("случаев с навыком ошибки", n, "без навыка", len(without))
print("сервис нашёл задачу, навык известен:", share(len(covered), n))
print(
    "сервис нашёл задачу, навыка нет:",
    share(sum(bool(r["service"]) for r in without), len(without)),
)
print(
    "первая по условию без фильтра содержит навык:",
    share(sum(has_skill(r["condition_no_filter"], r["skill"]) for r in with_skill), n),
)
print(
    "первая по названию навыка без фильтра содержит навык:",
    share(sum(has_skill(r["skill_name_no_filter"], r["skill"]) for r in with_skill), n),
)
print(
    "название навыка изменило выбор внутри фильтра:",
    share(sum(r["service"] != r["condition_in_filter"] for r in covered), len(covered)),
)
empty = sorted({r["skill"] for r in with_skill if not r["service"]})
print("навыки без единой задачи для практики:", ", ".join(empty) or "нет")
print("таблица случаев:", OUT)
