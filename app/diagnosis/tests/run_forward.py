"""Run against the B4 preview only. Cost-bearing providers require explicit opt-in."""
import json
import re
from pathlib import Path
from statistics import mean, quantiles
from time import perf_counter

import httpx

HERE = Path(__file__).resolve().parent


def stats(values):
    if not values:
        return {"count": 0}
    p = quantiles(values, n=100, method="inclusive") if len(values) > 1 else values * 99
    return {"count": len(values), "mean": round(mean(values), 2),
            **{f"p{i}": round(p[i-1], 2) for i in (50, 90, 95, 99)}}


def run(client, case, attempts):
    payload = {"task_id": case["task_id"], "solution": case["solution"]}
    if "previous" in case:
        ref = attempts.get(case["previous"])
        if not ref:
            return {"ok": False, "request": None, "response": None, "error": "missing_previous_hint"}
        payload["previous_attempt_id"] = ref
    start = perf_counter()
    row = {"ok": False, "request": payload, "response": None}
    try:
        response = client.post("/forward", json=payload)
        row["client_ms"] = round((perf_counter() - start) * 1000, 3)
        row["status"] = response.status_code
        for key, value in re.findall(r"(\w+);dur=([0-9.]+)", response.headers.get("server-timing", "")):
            row[key + "_ms"] = float(value)
        data = response.json()
        row["response"] = data
        if response.status_code != 200:
            return row
        if data.get("action") == "hint":
            attempts[case["id"]] = data.get("attempt_id")
        row["ok"] = (all(data.get(k) == v for k, v in case["expected"].items())
                     and bool(data.get("message")) and bool(data.get("attempt_id"))
                     and "app_ms" in row and "diagnosis_ms" in row)
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        row["error"] = type(exc).__name__
        row.setdefault("client_ms", round((perf_counter() - start) * 1000, 3))
    return row



def execute(report, provider, repeat, save, *, port=8000):
    cases = json.loads((HERE / "forward_cases.json").read_text(encoding="utf-8"))
    rows = report["cases"]
    total = len(cases) * repeat
    summary = report["integration_tests"]
    summary.update(total=total, passed=0, failed=0, remaining=total)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=75, trust_env=False) as client:
        info = client.get("/info").raise_for_status().json()
        report["info"] = info
        if info["provider"] != provider:
            raise ValueError(f"Provider mismatch, active provider is {info['provider']}")
        print(info["model"], info["prompt_version"], flush=True)
        for i in range(repeat):
            attempts = {}
            for case in cases:
                row = run(client, case, attempts)
                row.update(case=case["id"], iteration=i+1, expected=case["expected"])
                rows.append(row)
                summary["passed" if row["ok"] else "failed"] += 1
                summary["remaining"] -= 1
                print(f"{len(rows)}/{total}", case["id"],
                      "PASS" if row["ok"] else "FAIL", row.get("client_ms"), "ms", flush=True)
                report["latency_ms"] = {
                    key: stats([r[key] for r in rows if r.get("status") == 200 and key in r])
                    for key in ("client_ms", "app_ms", "diagnosis_ms")
                }
                save()
    print(report["latency_ms"])
    return int(summary["failed"] > 0)


if __name__ == "__main__":
    import sys
    from subprocess import call
    raise SystemExit(call([sys.executable, "-m", "app.diagnosis.verify", *sys.argv[1:]], cwd=HERE.parents[2]))
