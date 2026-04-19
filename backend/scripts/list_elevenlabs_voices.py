#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import requests


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="List ElevenLabs voices available to your API key.")
    parser.add_argument("--api-key", default=os.getenv("ELEVENLABS_API_KEY", ""))
    parser.add_argument("--base-url", default=os.getenv("ELEVENLABS_API_BASE", "https://api.elevenlabs.io"))
    parser.add_argument(
        "--gender",
        default="female",
        help="Filter by gender label (female|male|all). Defaults to female.",
    )
    parser.add_argument("--out", default="", help="Optional path to write raw JSON payload.")
    return parser.parse_args()


def fetch_voices(base_url: str, api_key: str) -> dict[str, Any]:
    if not api_key.strip():
        raise SystemExit("Missing ELEVENLABS_API_KEY. Set it in env or pass --api-key.")
    headers = {"xi-api-key": api_key.strip()}
    resp = requests.get(f"{base_url.rstrip('/')}/v1/voices", headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()


def normalize_gender(value: str | None) -> str:
    return (value or "").strip().lower()


def should_include(voice: dict[str, Any], gender_filter: str) -> bool:
    if gender_filter == "all":
        return True
    labels = voice.get("labels") or {}
    gender = normalize_gender(labels.get("gender"))
    if not gender:
        return False
    return gender == gender_filter


def main() -> None:
    args = parse_args()
    gender_filter = (args.gender or "female").strip().lower()
    if gender_filter not in {"female", "male", "all"}:
        raise SystemExit("Invalid --gender value. Use female|male|all.")

    payload = fetch_voices(base_url=args.base_url, api_key=args.api_key)
    voices = payload.get("voices") or []
    if not isinstance(voices, list):
        raise SystemExit("Unexpected ElevenLabs response shape: `voices` is not a list.")

    filtered = [v for v in voices if isinstance(v, dict) and should_include(v, gender_filter)]
    filtered.sort(key=lambda v: str(v.get("name") or "").lower())

    print(f"Total voices returned: {len(voices)}")
    print(f"Voices after gender filter ({gender_filter}): {len(filtered)}")
    print("-" * 120)
    print(f"{'Name':24} {'Voice ID':24} {'Gender':8} {'Accent':12} {'Age':8} {'Category':12}")
    print("-" * 120)
    for voice in filtered:
        labels = voice.get("labels") or {}
        print(
            f"{str(voice.get('name') or '')[:24]:24} "
            f"{str(voice.get('voice_id') or '')[:24]:24} "
            f"{str(labels.get('gender') or '')[:8]:8} "
            f"{str(labels.get('accent') or '')[:12]:12} "
            f"{str(labels.get('age') or '')[:8]:8} "
            f"{str(voice.get('category') or '')[:12]:12}"
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print("-" * 120)
        print(f"Saved raw response: {out_path}")


if __name__ == "__main__":
    try:
        main()
    except requests.HTTPError as exc:
        body = ""
        try:
            body = f" body={exc.response.text[:500]}"
        except Exception:
            body = ""
        print(f"ElevenLabs request failed: {exc}{body}")
        sys.exit(1)
