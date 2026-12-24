from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.core.config import Settings
from app.diagnosis import ModelUnavailable
from app.diagnosis.stand.catalog import CATALOG
from app.services.retrieval import PracticeSearch


def test_index_candidates_and_families() -> None:
    search = PracticeSearch(Settings(), create_engine("sqlite://"))
    task = CATALOG["2D920F"][1]
    pool = set(CATALOG)
    result = search.rank(task, "power_laws", pool)
    assert {k for k, _ in result} == {"practice-01", "practice-02"}
    assert result[0][1] > result[1][1]
    search.cards[result[0][0]]["family"] = search.cards[task.task_id]["family"]
    assert search.rank(task, "power_laws", pool) == result[1:]
    assert search.rank(task, "power_laws", pool - {result[1][0]}) == []
    assert search.rank(task, "unknown", pool) == []
    assert search.rank(CATALOG["demo-02"][1], None, pool) == []
    assert {k for k, _ in search.rank(CATALOG["demo-01"][1], None, pool)} == {
        "practice-03", "practice-04"
    }
    with pytest.raises(ModelUnavailable):
        search.rank(task.model_copy(update={"condition": "changed"}), None, pool)


def test_wrong_revision_and_corrupt_index(tmp_path: Path) -> None:
    engine = create_engine("sqlite://")
    with pytest.raises(ValueError):
        PracticeSearch(Settings(e5_revision="other"), engine)
    path = tmp_path / "index.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        PracticeSearch(Settings(e5_index_path=path), engine)
