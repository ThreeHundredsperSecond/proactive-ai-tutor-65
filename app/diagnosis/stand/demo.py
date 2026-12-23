"""Single-card integration check. Run with python -m app.diagnosis.stand.demo."""
import asyncio
import json
from pathlib import Path
import os
from time import perf_counter

from ..service import DiagnosisService, Step, TaskReference, local_client

TASK = TaskReference(
    task_id="2D920F",
    condition="Решите уравнение (1/6)^(x-2) = 6^x.",
    numeric_answer=1,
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
    async with local_client() as client:
        response = await client.get("models")
        response.raise_for_status()
        ids = [m["id"] for m in response.json()["data"]]
        model = os.getenv("QWEN_MODEL") or (ids[0] if len(ids) == 1 else None)
        if model not in ids:
            raise SystemExit("Укажите доступный QWEN_MODEL")
        service = DiagnosisService(client, model)
        print(model, flush=True)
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
