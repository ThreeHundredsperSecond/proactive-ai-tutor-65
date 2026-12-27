"""Карточки задач ФИПИ для практики.

Отбор задач и проверка ответов описаны в docs/checkpoint-4/practice-catalog.md.
"""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.diagnosis import Step, TaskReference

CARDS_PATH = Path(__file__).with_name("fipi_cards.json")


def _reference(card: dict[str, Any]) -> TaskReference:
    return TaskReference(
        task_id=card["task_id"],
        condition=card["condition"],
        # Ответ хранится строкой, чтобы 0.994 не прошёл через float.
        numeric_answer=Decimal(card["numeric_answer"]),
        steps=[Step(**step) for step in card["steps"]],
    )


_data = json.loads(CARDS_PATH.read_text(encoding="utf-8"))

FIPI_SKILLS: dict[str, str] = _data["skills"]
FIPI_GROUPS: dict[str, tuple[str, str]] = {
    card["task_id"]: (card["topic"], card["family"]) for card in _data["tasks"]
}
FIPI_CATALOG: dict[str, tuple[str, TaskReference]] = {
    card["task_id"]: (card["title"], _reference(card)) for card in _data["tasks"]
}
