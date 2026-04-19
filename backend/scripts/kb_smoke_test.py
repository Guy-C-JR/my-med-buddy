#!/usr/bin/env python3
"""
KB endpoint smoke test for MedBuddy backend.

Usage:
  python backend/scripts/kb_smoke_test.py
  python backend/scripts/kb_smoke_test.py --base-url http://127.0.0.1:8000 --drug-a warfarin --drug-b aspirin
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    payload: Any | None = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run MedBuddy KB smoke tests")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Backend base URL")
    parser.add_argument("--drug-a", default="warfarin")
    parser.add_argument("--drug-b", default="aspirin")
    parser.add_argument("--third-drug", default="metformin")
    parser.add_argument("--trial-drug", default="warfarin")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--show-json", action="store_true", help="Print response JSON for each check")
    return parser.parse_args()


async def fetch_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    json_body: Any | None = None,
    params: dict[str, Any] | None = None,
) -> tuple[bool, str, Any]:
    try:
        response = await client.request(method, url, json=json_body, params=params)
    except Exception as exc:
        return False, f"network_error: {exc}", None

    if not (200 <= response.status_code < 300):
        text = response.text[:400].replace("\n", " ")
        return False, f"http_{response.status_code}: {text}", None

    try:
        payload = response.json()
    except Exception:
        return False, "invalid_json", None

    return True, "ok", payload


async def run_smoke(args: argparse.Namespace) -> list[CheckResult]:
    base_url = args.base_url.rstrip("/")
    trial_drug_encoded = quote(args.trial_drug, safe="")

    results: list[CheckResult] = []

    async with httpx.AsyncClient(timeout=args.timeout) as client:
        ok, detail, payload = await fetch_json(client, "GET", f"{base_url}/health")
        if ok:
            status_ok = payload.get("status") == "healthy"
            results.append(
                CheckResult(
                    name="health",
                    ok=status_ok,
                    detail=f"status={payload.get('status')}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="health", ok=False, detail=detail, payload=payload))

        ok, detail, payload = await fetch_json(client, "GET", f"{base_url}/api/v1/kb/status")
        if ok:
            ready = bool(payload.get("ready", False))
            tables = payload.get("tables", {}) if isinstance(payload, dict) else {}
            results.append(
                CheckResult(
                    name="kb_status",
                    ok=ready,
                    detail=f"ready={ready}, tables={len(tables)}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="kb_status", ok=False, detail=detail, payload=payload))

        ok, detail, payload = await fetch_json(
            client,
            "GET",
            f"{base_url}/api/v1/drugs/search",
            params={"query": args.trial_drug, "limit": 5},
        )
        if ok:
            total = int(payload.get("total", 0)) if isinstance(payload, dict) else 0
            results.append(
                CheckResult(
                    name="drugs_search",
                    ok=total >= 0,
                    detail=f"total={total}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="drugs_search", ok=False, detail=detail, payload=payload))

        ok, detail, payload = await fetch_json(client, "GET", f"{base_url}/api/v1/drugs/{trial_drug_encoded}")
        if ok:
            name = (payload or {}).get("name") if isinstance(payload, dict) else None
            results.append(
                CheckResult(
                    name="drug_info",
                    ok=bool(name),
                    detail=f"name={name}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="drug_info", ok=False, detail=detail, payload=payload))

        ok, detail, payload = await fetch_json(
            client,
            "POST",
            f"{base_url}/api/v1/interactions/check",
            json_body=[args.drug_a, args.drug_b],
        )
        if ok:
            count = len(payload) if isinstance(payload, list) else 0
            results.append(
                CheckResult(
                    name="interactions_check",
                    ok=isinstance(payload, list),
                    detail=f"count={count}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="interactions_check", ok=False, detail=detail, payload=payload))

        ok, detail, payload = await fetch_json(
            client,
            "POST",
            f"{base_url}/api/v1/interactions/matrix",
            json_body={
                "medications": [args.drug_a, args.drug_b, args.third_drug],
                "include_external": False,
            },
        )
        if ok:
            interaction_count = int(payload.get("interaction_count", -1)) if isinstance(payload, dict) else -1
            results.append(
                CheckResult(
                    name="interactions_matrix",
                    ok=interaction_count >= 0,
                    detail=f"interaction_count={interaction_count}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="interactions_matrix", ok=False, detail=detail, payload=payload))

        ok, detail, payload = await fetch_json(
            client,
            "GET",
            f"{base_url}/api/v1/drugs/{trial_drug_encoded}/trials",
            params={"limit": 3},
        )
        if ok:
            count = int(payload.get("count", -1)) if isinstance(payload, dict) else -1
            results.append(
                CheckResult(
                    name="drug_trials",
                    ok=count >= 0,
                    detail=f"count={count}",
                    payload=payload,
                )
            )
        else:
            results.append(CheckResult(name="drug_trials", ok=False, detail=detail, payload=payload))

    return results


def print_results(results: list[CheckResult], show_json: bool) -> None:
    print("\nMedBuddy KB Smoke Test")
    print("=" * 60)
    for result in results:
        marker = "PASS" if result.ok else "FAIL"
        print(f"[{marker}] {result.name}: {result.detail}")
        if show_json and result.payload is not None:
            print(json.dumps(result.payload, indent=2, sort_keys=True))
            print("-" * 60)

    passed = sum(1 for item in results if item.ok)
    total = len(results)
    print("=" * 60)
    print(f"Summary: {passed}/{total} checks passed")


def main() -> None:
    args = parse_args()
    results = asyncio.run(run_smoke(args))
    print_results(results, show_json=args.show_json)

    has_failure = any(not result.ok for result in results)
    raise SystemExit(1 if has_failure else 0)


if __name__ == "__main__":
    main()
