"""Single-card integration check. Run with python -m app.diagnosis.stand.demo."""
import asyncio
import json
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from app.core.config import Settings

from ..provider import configured_service
from ..service import Step, TaskReference

TASK = TaskReference(
    task_id="2D920F",
    condition="Решите уравнение (1/6)^(x-2) = 6^x.",
    numeric_answer=Decimal(1),
    steps=[
        Step(id="s1", result="(6^(-1))^(x-2) = 6^(2-x)", skill_id="power_laws",
             hint="Как изменится знак показателя, если записать 1/6 как степень шестёрки?"),
        Step(id="s2", result="6^(2-x) = 6^x, поэтому 2-x = x",
             hint="Что можно сказать о показателях равных степеней с основанием 6?"),
        Step(id="s3", result="2 = 2x, x = 1", skill_id="linear_equation",
             hint="Проверь, с каким знаком ты перенёс слагаемое с x."),
    ],
)
CASES = json.loads(Path(__file__).with_name("demo_cases.json").read_text(encoding="utf-8"))


async def main():
    service = configured_service(Settings(llm_provider="local"))
    async with service.client:
        if not await service.ready():
            raise SystemExit("Укажите доступный QWEN_MODEL")
        print(service.model, flush=True)
        passed = True
        for solution, expected in CASES:
            start = perf_counter()
            result = await service.diagnose(TASK, solution)
            print(expected, round(perf_counter()-start, 2), result.model_dump_json(), flush=True)
            passed &= result.verdict == expected
            if expected == "incorrect":
                passed &= (result.first_error_step, result.suggested_skill_id) == (1, "power_laws")
        if not passed:
            raise SystemExit("Есть расхождения с ожиданиями")


if __name__ == "__main__":
    asyncio.run(main())
