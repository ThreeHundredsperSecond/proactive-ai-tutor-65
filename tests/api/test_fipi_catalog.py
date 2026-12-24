import csv
import json
import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.seed_demo import seed_demo
from app.db.tasks import get_task, get_task_reference
from app.services.fipi_catalog import FIPI_CATALOG, FIPI_GROUPS
from app.services.practice_catalog import CATALOG, SKILLS, manifest
from app.services.retrieval import PracticeSearch

ROOT = Path(__file__).parents[2]
BANK = ROOT / "data/fipi/2026-10-31-profile/tasks"
CASES = ROOT / "research/checkpoint-4/practice/cases.csv"


@pytest.fixture(scope="module")
def search() -> PracticeSearch:
    return PracticeSearch(Settings(), create_engine("sqlite://"))


@pytest.mark.parametrize("task_id", list(FIPI_CATALOG))
def test_card_matches_bank_and_hides_answer(task_id: str) -> None:
    title, task = FIPI_CATALOG[task_id]
    source = json.loads((BANK / f"{task_id}.json").read_text(encoding="utf-8"))
    kinds = [m["values"] for m in source["metadata"] if m["label"] == "Тип ответа:"]
    assert kinds == [["Краткий ответ"]]
    # задачи с рисунком в текстовый каталог не берём
    assert source["assets"] == []
    assert "[Рисунок]" not in task.condition
    assert title and task.numeric_answer is not None
    # в карточке нет лишних нулей вроде 0.50
    assert format(task.numeric_answer.normalize(), "f") == str(task.numeric_answer)

    answer = str(task.numeric_answer).replace(".", ",")
    # ответ ищем как отдельное число, 6 внутри 36 или 0,6 не считается
    number = re.compile(rf"(?<!\d)(?<!\d,){re.escape(answer)}(?!,?\d)")
    assert 1 <= len(task.steps) <= 4
    assert number.search(task.steps[-1].result.replace(".", ","))
    for step in task.steps:
        assert not number.search(step.hint.replace(".", ","))
        assert step.skill_id is None or step.skill_id in SKILLS


def test_catalog_ids_do_not_clash() -> None:
    assert len(CATALOG) == 7 + len(FIPI_CATALOG)
    assert [c["id"] for c in manifest()] == sorted(CATALOG)
    assert FIPI_GROUPS.keys() == FIPI_CATALOG.keys()


def test_twin_task_is_never_recommended(search: PracticeSearch) -> None:
    # 6888FA и B4CB9F отличаются только числами, это одно семейство
    assert search.cards["6888FA"]["family"] == search.cards["B4CB9F"]["family"]
    ranked = search.rank(CATALOG["6888FA"][1], "local_extreme_sign", set(search.cards))
    assert ranked and "B4CB9F" not in {k for k, _ in ranked}


def test_single_skill_gives_no_recommendation(search: PracticeSearch) -> None:
    # навык есть только у одной задачи каталога, сервис должен вернуть complete
    task = CATALOG["37eA9D"][1]
    assert search.rank(task, "exponential_equation", set(search.cards)) == []


def test_recommendations_match_saved_cases(search: PracticeSearch) -> None:
    with CASES.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > len(CATALOG)
    for row in rows:
        task = CATALOG[row["source"]][1]
        ranked = search.rank(task, row["skill"] or None, set(search.cards))
        assert (ranked[0][0] if ranked else "") == row["service"], row
        if ranked and row["skill"]:
            best = search.cards[ranked[0][0]]
            assert row["skill"] in best["skills"]
            assert best["family"] != search.cards[row["source"]]["family"]


def test_seed_loads_fipi_cards(session: Session) -> None:
    seed_demo(session)
    assert seed_demo(session) == 0
    for task_id, (title, reference) in FIPI_CATALOG.items():
        public = get_task(session, task_id)
        assert public is not None and public.title == title
        assert set(public.model_dump()) == {"task_id", "title", "condition"}
        assert get_task_reference(session, task_id) == reference
