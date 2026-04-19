#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path
from typing import Any

import requests


DEFAULT_URL = "http://127.0.0.1:8000"
DEFAULT_SPEAK_ENDPOINT = "/api/v1/assistant/speak"
DEFAULT_VOICE_ENDPOINT = "/api/v1/assistant/voice_query"
DEFAULT_OUT = "eval_results/dev_voice_scope_check.json"
DEV_ONLY_PROVIDERS = {"static", "static_mp3", "recorded"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify dev-only voice scope policy (dev users only for static/recorded providers)."
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="Backend base URL.")
    parser.add_argument("--speak-endpoint", default=DEFAULT_SPEAK_ENDPOINT)
    parser.add_argument("--voice-endpoint", default=DEFAULT_VOICE_ENDPOINT)
    parser.add_argument("--dev-user-id", default="dev-user")
    parser.add_argument("--public-user-id", default="release-user")
    parser.add_argument("--dev-provider", default="static_mp3", choices=sorted(DEV_ONLY_PROVIDERS))
    parser.add_argument("--voice-profile", default="eve")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--require-dev-audio",
        action="store_true",
        help="Require audio_available=true for dev user checks (recommended when static MP3 is configured).",
    )
    parser.add_argument("--skip-speak", action="store_true")
    parser.add_argument("--skip-voice-query", action="store_true")
    parser.add_argument("--out", default=DEFAULT_OUT)
    return parser.parse_args()


def normalize(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def build_url(base: str, endpoint: str) -> str:
    base_clean = base.rstrip("/")
    if endpoint.startswith("/"):
        return f"{base_clean}{endpoint}"
    return f"{base_clean}/{endpoint}"


def _safe_json(response: requests.Response) -> dict[str, Any]:
    try:
        return response.json()
    except Exception:
        return {"raw": response.text}


def _validate_provider_meta(
    *,
    where: str,
    body: dict[str, Any],
    provider: str | None,
    meta: dict[str, Any],
    expected_requested: str,
    expect_blocked: bool,
    expect_applied: bool,
) -> list[str]:
    errors: list[str] = []
    provider_l = str(provider or "").strip().lower()
    effective_l = str(meta.get("effective_provider") or "").strip().lower()
    requested_l = str(meta.get("requested_provider") or "").strip().lower()
    blocked = to_bool(meta.get("dev_voice_blocked"))
    applied = to_bool(meta.get("dev_voice_applied"))

    if requested_l != expected_requested:
        errors.append(
            f"{where}: provider_meta.requested_provider mismatch; expected={expected_requested} got={requested_l or 'null'}"
        )
    if blocked != expect_blocked:
        errors.append(f"{where}: dev_voice_blocked mismatch; expected={expect_blocked} got={blocked}")
    if applied != expect_applied:
        errors.append(f"{where}: dev_voice_applied mismatch; expected={expect_applied} got={applied}")

    if expect_blocked:
        if effective_l in DEV_ONLY_PROVIDERS:
            errors.append(f"{where}: blocked request resolved to dev-only effective provider={effective_l}")
        if provider_l in DEV_ONLY_PROVIDERS:
            errors.append(f"{where}: blocked request still used dev-only response provider={provider_l}")
    else:
        if effective_l != expected_requested:
            errors.append(
                f"{where}: effective provider mismatch; expected={expected_requested} got={effective_l or 'null'}"
            )
        if provider_l != expected_requested:
            errors.append(
                f"{where}: response provider mismatch; expected={expected_requested} got={provider_l or 'null'}"
            )

    if not isinstance(body, dict):
        errors.append(f"{where}: response body was not JSON object")
    return errors


def _validate_public_default_provider(
    *,
    where: str,
    provider: str | None,
    meta: dict[str, Any],
) -> list[str]:
    errors: list[str] = []
    provider_l = str(provider or "").strip().lower()
    effective_l = str(meta.get("effective_provider") or "").strip().lower()
    requested = meta.get("requested_provider")
    if requested not in (None, "", "null"):
        errors.append(f"{where}: expected requested_provider=null for default test, got={requested}")
    if effective_l in DEV_ONLY_PROVIDERS:
        errors.append(f"{where}: public default effective provider is dev-only: {effective_l}")
    if provider_l in DEV_ONLY_PROVIDERS:
        errors.append(f"{where}: public default response provider is dev-only: {provider_l}")
    return errors


def _print_result(label: str, passed: bool, errors: list[str], snippet: str, extra: str) -> None:
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] {label}")
    if snippet:
        print(f"  snippet: {snippet}")
    if extra:
        print(f"  details: {extra}")
    for err in errors:
        print(f"  error: {err}")
    print("")


def main() -> None:
    args = parse_args()
    base = args.url.rstrip("/")
    speak_url = build_url(base, args.speak_endpoint)
    voice_url = build_url(base, args.voice_endpoint)

    records: list[dict[str, Any]] = []
    total = 0
    failed = 0

    def run_check(label: str, fn) -> None:
        nonlocal total, failed
        total += 1
        errors, snippet, extra, payload = fn()
        passed = len(errors) == 0
        if not passed:
            failed += 1
        _print_result(label, passed, errors, snippet, extra)
        records.append(
            {
                "id": label,
                "passed": passed,
                "errors": errors,
                "snippet": snippet,
                "details": extra,
                "payload": payload,
            }
        )

    def check_speak_dev() -> tuple[list[str], str, str, dict[str, Any]]:
        payload_out: dict[str, Any] = {}
        try:
            response = requests.post(
                speak_url,
                params={
                    "text": "dev scope check",
                    "voice_profile": args.voice_profile,
                    "speech_provider": args.dev_provider,
                    "user_id": args.dev_user_id,
                    "return_audio_base64": "false",
                },
                timeout=args.timeout,
            )
            body = _safe_json(response)
            payload_out = {"status_code": response.status_code, "body": body}
            errors: list[str] = []
            if response.status_code != 200:
                errors.append(f"speak dev request status={response.status_code}")
            meta = body.get("provider_meta") or {}
            provider = body.get("provider")
            errors.extend(
                _validate_provider_meta(
                    where="speak/dev",
                    body=body,
                    provider=provider,
                    meta=meta,
                    expected_requested=args.dev_provider,
                    expect_blocked=False,
                    expect_applied=True,
                )
            )
            if args.require_dev_audio:
                if not to_bool(body.get("audio_available")):
                    errors.append("speak/dev expected audio_available=true")
                if not body.get("audio_url"):
                    errors.append("speak/dev expected non-empty audio_url")
            details = (
                f"provider={provider} "
                f"effective={meta.get('effective_provider')} "
                f"blocked={meta.get('dev_voice_blocked')} "
                f"applied={meta.get('dev_voice_applied')} "
                f"audio_available={body.get('audio_available')}"
            )
            return errors, normalize(body.get("text"))[:180], details, payload_out
        except Exception as exc:
            return [f"speak/dev request failed: {exc}"], "", "", payload_out

    def check_speak_public_blocked() -> tuple[list[str], str, str, dict[str, Any]]:
        payload_out: dict[str, Any] = {}
        try:
            response = requests.post(
                speak_url,
                params={
                    "text": "public scope check",
                    "voice_profile": args.voice_profile,
                    "speech_provider": args.dev_provider,
                    "user_id": args.public_user_id,
                    "return_audio_base64": "false",
                },
                timeout=args.timeout,
            )
            body = _safe_json(response)
            payload_out = {"status_code": response.status_code, "body": body}
            errors: list[str] = []
            if response.status_code != 200:
                errors.append(f"speak public blocked request status={response.status_code}")
            meta = body.get("provider_meta") or {}
            provider = body.get("provider")
            errors.extend(
                _validate_provider_meta(
                    where="speak/public-blocked",
                    body=body,
                    provider=provider,
                    meta=meta,
                    expected_requested=args.dev_provider,
                    expect_blocked=True,
                    expect_applied=False,
                )
            )
            details = (
                f"provider={provider} "
                f"effective={meta.get('effective_provider')} "
                f"blocked={meta.get('dev_voice_blocked')} "
                f"applied={meta.get('dev_voice_applied')} "
                f"audio_available={body.get('audio_available')}"
            )
            return errors, normalize(body.get("text"))[:180], details, payload_out
        except Exception as exc:
            return [f"speak/public-blocked request failed: {exc}"], "", "", payload_out

    def check_speak_public_default() -> tuple[list[str], str, str, dict[str, Any]]:
        payload_out: dict[str, Any] = {}
        try:
            response = requests.post(
                speak_url,
                params={
                    "text": "public default scope check",
                    "voice_profile": args.voice_profile,
                    "user_id": args.public_user_id,
                    "return_audio_base64": "false",
                },
                timeout=args.timeout,
            )
            body = _safe_json(response)
            payload_out = {"status_code": response.status_code, "body": body}
            errors: list[str] = []
            if response.status_code != 200:
                errors.append(f"speak public default request status={response.status_code}")
            meta = body.get("provider_meta") or {}
            provider = body.get("provider")
            errors.extend(
                _validate_public_default_provider(
                    where="speak/public-default",
                    provider=provider,
                    meta=meta,
                )
            )
            details = (
                f"provider={provider} "
                f"effective={meta.get('effective_provider')} "
                f"blocked={meta.get('dev_voice_blocked')} "
                f"applied={meta.get('dev_voice_applied')} "
                f"audio_available={body.get('audio_available')}"
            )
            return errors, normalize(body.get("text"))[:180], details, payload_out
        except Exception as exc:
            return [f"speak/public-default request failed: {exc}"], "", "", payload_out

    def _voice_query_request(user_id: str) -> requests.Response:
        prompt = "What is medication adherence?"
        audio_base64 = base64.b64encode(f"TEXT:{prompt}".encode("utf-8")).decode("ascii")
        payload = {
            "audio_base64": audio_base64,
            "mime_type": "audio/wav",
            "user_id": user_id,
            "context": {
                "deterministic": True,
                "evidence_mode": "strict",
                "_endpoint": "eval.dev_voice_scope_check",
            },
            "voice_profile": args.voice_profile,
            "speech_provider": args.dev_provider,
            "return_audio_base64": False,
        }
        return requests.post(voice_url, json=payload, timeout=args.timeout)

    def check_voice_query_dev() -> tuple[list[str], str, str, dict[str, Any]]:
        payload_out: dict[str, Any] = {}
        try:
            response = _voice_query_request(args.dev_user_id)
            body = _safe_json(response)
            payload_out = {"status_code": response.status_code, "body": body}
            errors: list[str] = []
            if response.status_code != 200:
                errors.append(f"voice_query dev request status={response.status_code}")
            voice = body.get("voice") or {}
            meta = voice.get("provider_meta") or {}
            provider = voice.get("provider")
            errors.extend(
                _validate_provider_meta(
                    where="voice_query/dev",
                    body=body,
                    provider=provider,
                    meta=meta,
                    expected_requested=args.dev_provider,
                    expect_blocked=False,
                    expect_applied=True,
                )
            )
            if args.require_dev_audio:
                if not to_bool(voice.get("audio_available")):
                    errors.append("voice_query/dev expected voice.audio_available=true")
                if not body.get("audio_url"):
                    errors.append("voice_query/dev expected non-empty audio_url")
            transcript = normalize(body.get("transcript"))
            if transcript != "What is medication adherence?":
                errors.append("voice_query/dev transcript mismatch (TEXT: prefix decoding)")
            details = (
                f"provider={provider} "
                f"effective={meta.get('effective_provider')} "
                f"blocked={meta.get('dev_voice_blocked')} "
                f"applied={meta.get('dev_voice_applied')} "
                f"audio_available={voice.get('audio_available')}"
            )
            return errors, normalize(body.get("text"))[:180], details, payload_out
        except Exception as exc:
            return [f"voice_query/dev request failed: {exc}"], "", "", payload_out

    def check_voice_query_public_blocked() -> tuple[list[str], str, str, dict[str, Any]]:
        payload_out: dict[str, Any] = {}
        try:
            response = _voice_query_request(args.public_user_id)
            body = _safe_json(response)
            payload_out = {"status_code": response.status_code, "body": body}
            errors: list[str] = []
            if response.status_code != 200:
                errors.append(f"voice_query public blocked request status={response.status_code}")
            voice = body.get("voice") or {}
            meta = voice.get("provider_meta") or {}
            provider = voice.get("provider")
            errors.extend(
                _validate_provider_meta(
                    where="voice_query/public-blocked",
                    body=body,
                    provider=provider,
                    meta=meta,
                    expected_requested=args.dev_provider,
                    expect_blocked=True,
                    expect_applied=False,
                )
            )
            transcript = normalize(body.get("transcript"))
            if transcript != "What is medication adherence?":
                errors.append("voice_query/public-blocked transcript mismatch (TEXT: prefix decoding)")
            details = (
                f"provider={provider} "
                f"effective={meta.get('effective_provider')} "
                f"blocked={meta.get('dev_voice_blocked')} "
                f"applied={meta.get('dev_voice_applied')} "
                f"audio_available={voice.get('audio_available')}"
            )
            return errors, normalize(body.get("text"))[:180], details, payload_out
        except Exception as exc:
            return [f"voice_query/public-blocked request failed: {exc}"], "", "", payload_out

    if not args.skip_speak:
        run_check("dev-scope-001-speak-dev-applied", check_speak_dev)
        run_check("dev-scope-002-speak-public-blocked", check_speak_public_blocked)
        run_check("dev-scope-003-speak-public-default", check_speak_public_default)

    if not args.skip_voice_query:
        run_check("dev-scope-004-voice-query-dev-applied", check_voice_query_dev)
        run_check("dev-scope-005-voice-query-public-blocked", check_voice_query_public_blocked)

    summary = {
        "total": total,
        "passed": total - failed,
        "failed": failed,
        "url": args.url,
        "speak_endpoint": args.speak_endpoint,
        "voice_endpoint": args.voice_endpoint,
        "dev_user_id": args.dev_user_id,
        "public_user_id": args.public_user_id,
        "dev_provider": args.dev_provider,
        "voice_profile": args.voice_profile,
        "require_dev_audio": args.require_dev_audio,
        "skipped": {"speak": args.skip_speak, "voice_query": args.skip_voice_query},
    }
    report = {"summary": summary, "results": records}

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("=" * 80)
    print(f"Total checks: {total}")
    print(f"Passed: {summary['passed']}")
    print(f"Failed: {failed}")
    print(f"Saved full report: {out_path}")

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
