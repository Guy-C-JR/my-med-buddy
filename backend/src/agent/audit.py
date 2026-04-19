from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class EveAuditLogger:
    def __init__(self, path: str | None = None) -> None:
        self.path = Path(path or "backend/logs/eve_audit.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        *,
        user_id: str | None,
        intent: str,
        evidence_ids: list[str],
        tools_called: list[str],
        safety: dict[str, Any] | None = None,
        refused_reason: str | None = None,
    ) -> None:
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id,
            "intent": intent,
            "refused_reason": refused_reason,
            "evidence_ids": evidence_ids,
            "tools_called": tools_called,
            "guardrail_blocked": bool((safety or {}).get("blocked", False)),
            "guardrail_reason": (safety or {}).get("reason"),
            "policy_refusal": (safety or {}).get("policy_refusal"),
        }
        try:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        except Exception:
            # Audit logging should never break request processing.
            pass
