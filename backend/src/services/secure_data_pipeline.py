"""
Secure data pipeline scaffolding for app -> database storage.

Goals:
- Receive app telemetry/clinical events
- Redact and hash patient identifiers
- Persist envelope safely for downstream analytics/training pipelines
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, DateTime, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class AppDataEvent(Base):
    __tablename__ = "app_data_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_hash: Mapped[str] = mapped_column(String(128), index=True)
    source: Mapped[str] = mapped_column(String(32), default="ios-app")
    event_type: Mapped[str] = mapped_column(String(128), index=True)
    schema_version: Mapped[str] = mapped_column(String(16), default="1.0")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    encrypted_blob: Mapped[str | None] = mapped_column(Text, nullable=True)
    checksum_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ModelFeedbackEvent(Base):
    __tablename__ = "model_feedback_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    interaction_id: Mapped[str] = mapped_column(String(128), index=True)
    user_hash: Mapped[str] = mapped_column(String(128), index=True)
    rating: Mapped[int] = mapped_column()
    correction: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SecureDataPipeline:
    """Database-backed ingestion pipeline with privacy-preserving defaults."""

    def __init__(self, database_url: str | None = None) -> None:
        default_sqlite = "sqlite:///backend/data/secure_pipeline.db"
        self.database_url = database_url or os.getenv("MEDBUDDY_PIPELINE_DB_URL", default_sqlite)
        self._engine = create_engine(self.database_url, future=True)
        self._hmac_key = os.getenv("APP_DATA_HMAC_KEY", "change-me-in-production")
        self._encryption_key = os.getenv("APP_DATA_ENCRYPTION_KEY")
        Path("backend/data").mkdir(parents=True, exist_ok=True)

    def initialize(self) -> None:
        Base.metadata.create_all(self._engine)

    def ingest_app_event(
        self,
        user_id: str,
        event_type: str,
        payload: dict[str, Any],
        source: str = "ios-app",
        schema_version: str = "1.0",
    ) -> dict[str, Any]:
        self.initialize()

        event_id = f"evt_{uuid4().hex}"
        user_hash = self._hash_user_id(user_id)
        sanitized_payload = self._sanitize_payload(payload)
        checksum = self._checksum(sanitized_payload)
        encrypted_blob = self._encrypt_payload(sanitized_payload)

        event = AppDataEvent(
            id=event_id,
            user_hash=user_hash,
            source=source,
            event_type=event_type,
            schema_version=schema_version,
            payload=sanitized_payload,
            encrypted_blob=encrypted_blob,
            checksum_sha256=checksum,
        )

        with Session(self._engine) as session:
            session.add(event)
            session.commit()

        return {
            "event_id": event_id,
            "user_hash": user_hash,
            "checksum_sha256": checksum,
            "stored_at": datetime.now(timezone.utc).isoformat(),
        }

    def ingest_model_feedback(
        self,
        interaction_id: str,
        user_id: str,
        rating: int,
        correction: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.initialize()
        feedback_id = f"fb_{uuid4().hex}"
        user_hash = self._hash_user_id(user_id)

        row = ModelFeedbackEvent(
            id=feedback_id,
            interaction_id=interaction_id,
            user_hash=user_hash,
            rating=rating,
            correction=correction,
            feedback_metadata=metadata or {},
        )

        with Session(self._engine) as session:
            session.add(row)
            session.commit()

        return {"feedback_id": feedback_id, "stored_at": datetime.now(timezone.utc).isoformat()}

    def export_training_queue(self, output_path: str, limit: int = 1000) -> dict[str, Any]:
        """
        Export a JSONL queue for downstream training jobs.
        This forms the app-data -> foundation-model bridge scaffold.
        """
        self.initialize()
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)

        exported = 0
        with Session(self._engine) as session, output.open("w", encoding="utf-8") as fh:
            rows = (
                session.query(AppDataEvent)
                .order_by(AppDataEvent.created_at.desc())
                .limit(limit)
                .all()
            )
            for row in rows:
                record = {
                    "event_id": row.id,
                    "event_type": row.event_type,
                    "source": row.source,
                    "payload": row.payload,
                    "created_at": row.created_at.isoformat(),
                }
                fh.write(json.dumps(record) + "\n")
                exported += 1

        return {"output_path": str(output), "records_exported": exported}

    def _hash_user_id(self, user_id: str) -> str:
        digest = hmac.new(self._hmac_key.encode("utf-8"), user_id.encode("utf-8"), hashlib.sha256)
        return digest.hexdigest()

    def _checksum(self, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def _sanitize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Basic redaction rules; expand for PHI policy.
        blocked_keys = {"ssn", "social_security_number", "credit_card", "raw_image_base64"}
        sanitized: dict[str, Any] = {}
        for key, value in payload.items():
            if key.lower() in blocked_keys:
                sanitized[key] = "[REDACTED]"
            else:
                sanitized[key] = value
        return sanitized

    def _encrypt_payload(self, payload: dict[str, Any]) -> str | None:
        """
        Placeholder encryption pipeline.
        In production: replace with envelope encryption (KMS + AES-GCM).
        """
        if not self._encryption_key:
            return None
        serialized = json.dumps(payload, sort_keys=True)
        digest = hmac.new(
            self._encryption_key.encode("utf-8"),
            serialized.encode("utf-8"),
            hashlib.sha256,
        )
        return f"sealed::{digest.hexdigest()}"
