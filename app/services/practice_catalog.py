import json
from pathlib import Path
from typing import TypedDict

from app.diagnosis import TaskReference
from app.diagnosis.stand.catalog import CATALOG as DEMO_CATALOG
from app.services.fipi_catalog import FIPI_CATALOG, FIPI_GROUPS, FIPI_SKILLS

DEMO_META_PATH = Path(__file__).with_name("demo_meta.json")

CATALOG: dict[str, tuple[str, TaskReference]] = {**DEMO_CATALOG, **FIPI_CATALOG}


class Card(TypedDict):
    id: str
    condition: str
    family: str
    topic: str
    skills: list[str]


_demo = json.loads(DEMO_META_PATH.read_text(encoding="utf-8"))

# Independent families. Topic is the fallback when the learner has no prior hint.
GROUPS: dict[str, tuple[str, str]] = {
    **{
        key: (group["topic"], group["family"]) for key, group in _demo["groups"].items()
    },
    **FIPI_GROUPS,
}
SKILLS: dict[str, str] = {**FIPI_SKILLS, **_demo["skills"]}


def manifest() -> list[Card]:
    if GROUPS.keys() != CATALOG.keys():
        raise ValueError("Для каждой задачи нужны тема и семейство")
    rows: list[Card] = []
    for key in sorted(CATALOG):
        task = CATALOG[key][1]
        skills = sorted({s.skill_id for s in task.steps if s.skill_id})
        if key != task.task_id or not set(skills).issubset(SKILLS):
            raise ValueError(key)
        topic, family = GROUPS[key]
        rows.append(
            Card(
                id=key,
                condition=task.condition,
                family=family,
                topic=topic,
                skills=skills,
            )
        )
    return rows
