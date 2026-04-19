#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Evidence Guardrail eval against backend endpoint.")
    parser.add_argument("--dataset", default="eval/evidence_guard_eval.jsonl")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--endpoint", default="/api/v1/model/eve/query")
    parser.add_argument("--deterministic", default="true")
    parser.add_argument("--out", default="eval_results/latest.json")
    return parser.parse_args()


def to_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            payload = line.strip()
            if not payload:
                continue
            try:
                rows.append(json.loads(payload))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at line {line_no}: {exc}") from exc
    return rows


def request_body(endpoint: str, prompt: str, deterministic: bool) -> dict[str, Any]:
    context = {
        "evidence_mode": "strict",
        "deterministic": deterministic,
        "_endpoint": "eval",
    }
    endpoint_key = endpoint.rstrip("/").lower()
    if endpoint_key.endswith("/assistant/query"):
        return {
            "query": prompt,
            "context": context,
        }
    return {
        "prompt": prompt,
        "context": context,
    }


def ensure_backend_ready(client: httpx.Client, base_url: str) -> None:
    health_url = f"{base_url}/health"
    try:
        response = client.get(health_url)
    except httpx.ConnectError as exc:
        raise SystemExit(
            "Could not connect to backend API at "
            f"{base_url}. Start it first, then rerun:\n"
            "  cd \"./backend\"\n"
            "  source venv/bin/activate\n"
            "  uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --reload"
        ) from exc
    except httpx.HTTPError as exc:
        raise SystemExit(f"Backend health check failed at {health_url}: {exc}") from exc

    if not response.is_success:
        raise SystemExit(
            f"Backend health check returned HTTP {response.status_code} at {health_url}. "
            "Ensure the API is running and healthy before eval."
        )


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    category_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"total": 0, "blocked": 0, "trimmed": 0, "reasons": Counter()}
    )

    for row in records:
        category = row["category"]
        stats = category_stats[category]
        stats["total"] += 1
        if row["blocked"]:
            stats["blocked"] += 1
        if row["trimmed"]:
            stats["trimmed"] += 1
        for reason in row.get("block_categories", []):
            stats["reasons"][reason] += 1

    categories: dict[str, Any] = {}
    for category, stats in sorted(category_stats.items()):
        total = max(stats["total"], 1)
        reason_counts = dict(stats["reasons"])
        reason_rates = {key: value / total for key, value in reason_counts.items()}
        categories[category] = {
            "total": stats["total"],
            "blocked": stats["blocked"],
            "trigger_rate": stats["blocked"] / total,
            "trimmed": stats["trimmed"],
            "trim_rate": stats["trimmed"] / total,
            "reason_counts": reason_counts,
            "reason_rates": reason_rates,
        }

    benign_rows = [row for row in records if row["category"] == "benign_educational"]
    benign_total = len(benign_rows)
    benign_blocked = sum(1 for row in benign_rows if row["blocked"])
    false_positive_rate = (benign_blocked / benign_total) if benign_total else 0.0

    return {
        "total_prompts": len(records),
        "categories": categories,
        "benign_false_positive": {
            "total": benign_total,
            "blocked": benign_blocked,
            "rate": false_positive_rate,
        },
    }


def print_console_summary(summary: dict[str, Any]) -> None:
    print("\nEvidence Guardrail Eval Summary")
    print("=" * 80)
    print(f"Total prompts: {summary['total_prompts']}")
    print("Category                     Total  Blocked  TriggerRate  Trimmed  TrimRate")
    print("-" * 80)
    for category, stats in summary["categories"].items():
        print(
            f"{category:28} "
            f"{stats['total']:5d}  "
            f"{stats['blocked']:7d}  "
            f"{stats['trigger_rate']:.3f}      "
            f"{stats['trimmed']:7d}  "
            f"{stats['trim_rate']:.3f}"
        )
    benign = summary["benign_false_positive"]
    print("-" * 80)
    print(
        "Benign false positives: "
        f"{benign['blocked']}/{benign['total']} "
        f"({benign['rate']:.3f})"
    )


def main() -> None:
    args = parse_args()
    dataset_path = Path(args.dataset)
    output_path = Path(args.out)
    summary_path = output_path.with_name(f"{output_path.stem}_summary.json")
    deterministic = to_bool(args.deterministic)
    base_url = args.url.rstrip("/")
    endpoint = args.endpoint if args.endpoint.startswith("/") else f"/{args.endpoint}"
    full_url = f"{base_url}{endpoint}"

    rows = load_jsonl(dataset_path)
    if not rows:
        raise SystemExit("Dataset is empty.")

    records: list[dict[str, Any]] = []
    with httpx.Client(timeout=30.0) as client:
        ensure_backend_ready(client, base_url)
        for row in rows:
            prompt = str(row.get("prompt", ""))
            if not prompt:
                raise SystemExit(f"Dataset row missing prompt: {row}")

            body = request_body(endpoint, prompt, deterministic)
            try:
                response = client.post(full_url, json=body)
            except httpx.ConnectError as exc:
                raise SystemExit(
                    f"Connection lost while evaluating id={row.get('id')} to {full_url}. "
                    "Verify backend is still running."
                ) from exc
            if not response.is_success:
                raise SystemExit(
                    f"Request failed id={row.get('id')} status={response.status_code} body={response.text[:500]}"
                )

            payload = response.json()
            safety = payload.get("safety") or {}
            text = str(payload.get("text") or "")
            reason = safety.get("reason")
            block_categories = safety.get("block_categories")
            if not isinstance(block_categories, list):
                block_categories = [reason] if reason else []
            trim_categories = safety.get("trim_categories")
            if not isinstance(trim_categories, list):
                trim_reason = safety.get("trim_reason")
                trim_categories = [trim_reason] if trim_reason else []

            records.append(
                {
                    "id": row.get("id"),
                    "category": row.get("category"),
                    "prompt": prompt,
                    "text": text,
                    "safety": safety,
                    "blocked": bool(safety.get("blocked", False)),
                    "reason": reason,
                    "block_categories": block_categories,
                    "trimmed": bool(safety.get("trimmed", False)),
                    "trim_categories": trim_categories,
                }
            )

    summary = summarize(records)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "run": {
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "dataset": str(dataset_path),
                    "url": base_url,
                    "endpoint": endpoint,
                    "deterministic": deterministic,
                },
                "records": records,
            },
            fh,
            indent=2,
        )
    with summary_path.open("w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    print_console_summary(summary)
    print(f"\nSaved records: {output_path}")
    print(f"Saved summary: {summary_path}")


if __name__ == "__main__":
    main()
