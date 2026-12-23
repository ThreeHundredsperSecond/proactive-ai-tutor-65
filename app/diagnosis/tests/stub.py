"""A test dependency for API integration. No network or provider credentials."""
from app.diagnosis import DiagnosisResult, ModelUnavailable, TaskReference


class StubDiagnosis:
    model = "test-stub"

    def __init__(self, result: DiagnosisResult | None = None):
        self.result = result

    async def ready(self) -> bool:
        return self.result is not None

    async def diagnose(self, task: TaskReference, solution: str) -> DiagnosisResult:
        if self.result is None:
            raise ModelUnavailable("Simulated outage")
        return self.result.model_copy(deep=True)
