"""Cosine search over a fixed catalog. Embeddings are built offline."""

import asyncio
import math
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.tasks import TaskRecord
from app.diagnosis import ModelUnavailable, TaskReference
from app.services.practice_catalog import SKILLS, Card, manifest


class Index(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    model: str
    revision: str
    tasks: list[dict[str, object]]
    skills: dict[str, str]
    vectors: dict[str, list[float]]


class PracticeSearch:
    def __init__(self, settings: Settings, engine: Engine):
        self.engine = engine
        path = settings.e5_index_path or Path(__file__).with_name("e5.json")
        data = Index.model_validate_json(path.read_bytes())
        cards = manifest()
        if (
            data.model != settings.e5_model
            or data.revision != settings.e5_revision
            or data.tasks != cards
            or data.skills != SKILLS
        ):
            raise ValueError("Индекс не соответствует модели или каталогу")
        self.cards: dict[str, Card] = {c["id"]: c for c in cards}
        self.vectors = data.vectors
        keys = {f"{kind}/{k}" for k in self.cards for kind in ("query", "passage")}
        keys.update(f"skill/{s}" for s in SKILLS)
        if keys != set(self.vectors) or any(
            len(v) != 384 or abs(math.hypot(*v) - 1) > 0.001
            for v in self.vectors.values()
        ):
            raise ValueError("Неполный или повреждённый индекс E5")

    def _available(self) -> set[str]:
        stmt = select(TaskRecord.task_id, TaskRecord.condition).where(
            TaskRecord.task_id.in_(self.cards.keys()),
            TaskRecord.reference_steps.is_not(None),
        )
        with Session(self.engine) as session:
            return {
                k
                for k, condition in session.execute(stmt)
                if self.cards[k]["condition"] == condition
            }

    async def ready(self) -> bool:
        return bool(await asyncio.to_thread(self._available))

    def rank(
        self, task: TaskReference, skill_id: str | None, available: set[str]
    ) -> list[tuple[str, float]]:
        source = self.cards.get(task.task_id)
        if (
            source is None
            or source["condition"] != task.condition
            or task.task_id not in available
        ):
            raise ModelUnavailable("Задача отсутствует в текущем индексе")
        query = self.vectors["query/" + task.task_id]
        skill = self.vectors.get("skill/" + skill_id) if skill_id else None
        if skill_id and not skill:
            return []
        scores = []
        for key, card in self.cards.items():
            if (
                key not in available
                or key == task.task_id
                or card["family"] == source["family"]
            ):
                continue
            if skill_id:
                if skill_id not in card["skills"]:
                    continue
            elif card["topic"] != source["topic"]:
                continue
            passage = self.vectors["passage/" + key]
            score = math.fsum(x * y for x, y in zip(query, passage, strict=True))
            if skill:
                score = (
                    score
                    + math.fsum(x * y for x, y in zip(skill, passage, strict=True))
                ) / 2
            scores.append((key, score))
        return sorted(scores, key=lambda pair: (-pair[1], pair[0]))

    async def recommend(self, task: TaskReference, skill_id: str | None) -> str | None:
        available = await asyncio.to_thread(self._available)
        ranked = self.rank(task, skill_id, available)
        return ranked[0][0] if ranked else None
