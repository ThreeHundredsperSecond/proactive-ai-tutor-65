from typing import TypedDict

from app.diagnosis import TaskReference
from app.diagnosis.stand.catalog import CATALOG as DEMO_CATALOG
from app.services.fipi_catalog import FIPI_CATALOG, FIPI_GROUPS, FIPI_SKILLS

# Демонстрационные задачи стенда и задачи ФИПИ с проверенными ответами.
CATALOG: dict[str, tuple[str, TaskReference]] = {**DEMO_CATALOG, **FIPI_CATALOG}


class Card(TypedDict):
    id: str
    condition: str
    family: str
    topic: str
    skills: list[str]


# Independent families. Topic is the fallback when the learner has no prior hint.
GROUPS = {
    "2D920F": ("exponential", "reciprocal_base"),
    "demo-01": ("linear", "ax_plus_b"),
    "demo-02": ("geometry", "rectangle_area"),
    "practice-01": ("exponential", "product"),
    "practice-02": ("exponential", "nested_power"),
    "practice-03": ("linear", "brackets"),
    "practice-04": ("linear", "quotient"),
    **FIPI_GROUPS,
}
SKILLS = {
    **FIPI_SKILLS,
    "power_laws": "Свойства степеней",
    "linear_equation": "Решение линейного уравнения",
}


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
