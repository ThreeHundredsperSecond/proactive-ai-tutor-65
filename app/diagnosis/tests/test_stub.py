import asyncio

import pytest

from app.diagnosis import DiagnosisResult, ModelUnavailable
from app.diagnosis.stand.demo import TASK
from app.diagnosis.tests.stub import StubDiagnosis


def test_injected_result_and_outage():
    result = DiagnosisResult(verdict="uncertain", message="Поясни последний шаг.")
    assert asyncio.run(StubDiagnosis(result).diagnose(TASK, "…")) == result
    with pytest.raises(ModelUnavailable):
        asyncio.run(StubDiagnosis().diagnose(TASK, "…"))
