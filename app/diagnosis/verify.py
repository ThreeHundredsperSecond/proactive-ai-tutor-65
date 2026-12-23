"""Run from the repository root with python -m app.diagnosis.verify."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

import httpx
import pytest

from .tests import run_forward


class Results:
    def __init__(self):
        self.items = {}

    def pytest_runtest_logreport(self, report):
        item = self.items.setdefault(report.nodeid, {
            "id": report.nodeid, "outcome": "passed", "duration_ms": 0.0,
        })
        item["duration_ms"] = round(item["duration_ms"] + report.duration * 1000, 3)
        if report.failed or (report.skipped and item["outcome"] != "failed"):
            item.update(outcome=report.outcome, phase=report.when, reason=str(report.longrepr))

    def summary(self, exit_code):
        items = list(self.items.values())
        counts = {k: sum(i["outcome"] == k for i in items) for k in ("passed", "failed", "skipped")}
        return dict(total=len(items), exit_code=int(exit_code), **counts, tests=items)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="Only pytest, no live requests")
    parser.add_argument("--provider", choices=("local", "yandex"), default="local")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--port", type=int, default=8000, help="Local FastAPI port")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    folder = Path(__file__).resolve().parent
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    reports = folder / "reports"
    reports.mkdir(exist_ok=True)
    path = reports / f"{stamp}.json"
    start = perf_counter()
    report = {"utc": stamp, "status": "incomplete", "offline": args.offline,
              "info": None, "pytest": None, "integration_tests": {"status": "not_run"},
              "latency_ms": {}, "cases": []}

    def save():
        report["elapsed_ms"] = round((perf_counter() - start) * 1000, 3)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    print(path, flush=True)
    save()
    tests = [str(folder / "tests")]
    contract = folder.parents[1] / "tests/api/test_contract.py"
    if contract.exists():
        tests.append(str(contract))
    results = Results()
    code = int(pytest.main(["-q", *tests], plugins=[results]))
    report["pytest"] = results.summary(code)
    save()
    if not code and not args.offline:
        integration = report["integration_tests"]
        integration["status"] = "running"
        try:
            code = run_forward.execute(report, args.provider, args.repeat, save, port=args.port)
            integration["status"] = "failed" if code else "passed"
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            integration.update(status="error", error=str(exc))
            print(exc)
            code = 1
    report["status"] = "failed" if code else "passed"
    save()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
