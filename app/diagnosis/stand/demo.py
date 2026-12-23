"""Single-card integration check. Run with python -m app.diagnosis.stand.demo."""
import asyncio
import json
from pathlib import Path
from time import perf_counter

from app.core.config import Settings

from ..provider import configured_service
from .catalog import TASK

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
