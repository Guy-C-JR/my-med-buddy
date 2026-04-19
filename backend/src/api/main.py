"""
MedBuddy Backend API
FastAPI-based REST API for the MedBuddy application.
"""

import os
import sys
import logging
import base64
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional, List, Any, Dict
from datetime import datetime

from fastapi import FastAPI, HTTPException, Depends, status, BackgroundTasks, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field

# Make src/ importable for service modules
sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.eve_agent import EVEAgent
from services.ehr_sync_service import EHRSyncService
from services.voice_ai_toolkit_service import VoiceAIToolkitService
from services.model_gateway import FoundationModelGateway
from services.knowledge_base_service import KnowledgeBaseService
from voice.stt_service import STTService
from voice.tts_service import TTSService
from api.routes.medication_scan import router as medication_scan_router

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Service singletons
ehr_sync_service = EHRSyncService()
voice_toolkit_service = VoiceAIToolkitService()
foundation_gateway = FoundationModelGateway()
knowledge_base_service = KnowledgeBaseService()
eve_agent = EVEAgent(model_gateway=foundation_gateway, knowledge_base_service=knowledge_base_service)
stt_service = STTService()
tts_service = TTSService()
_secure_data_pipeline = None


def _parse_csv_env(var_name: str) -> set[str]:
    raw = os.getenv(var_name, "")
    values = [v.strip().lower() for v in raw.split(",") if v and v.strip()]
    return set(values)


def _public_tts_provider() -> str:
    return (os.getenv("EVE_PUBLIC_TTS_PROVIDER", os.getenv("TTS_PROVIDER", "null")).strip().lower() or "null")


def _dev_tts_allowlist() -> set[str]:
    return _parse_csv_env("EVE_DEV_USER_IDS")


def _is_dev_voice_user(user_id: Optional[str], context: Optional[Dict[str, Any]]) -> bool:
    allowlist = _dev_tts_allowlist()
    if not allowlist:
        return False

    candidates: list[str] = []
    if user_id:
        candidates.append(user_id)
    if isinstance(context, dict):
        for key in ("user_id", "dev_user_id", "user_email", "email"):
            value = context.get(key)
            if value is not None:
                candidates.append(str(value))

    normalized = {c.strip().lower() for c in candidates if c and str(c).strip()}
    return bool(normalized & allowlist)


def _resolve_effective_speech_provider(
    *,
    requested_provider: Optional[str],
    user_id: Optional[str],
    context: Optional[Dict[str, Any]],
) -> tuple[str, Dict[str, Any]]:
    dev_only_providers = {"static", "static_mp3", "recorded"}
    public_provider = _public_tts_provider()
    requested = (requested_provider or "").strip().lower() or None
    allowed_dev_user = _is_dev_voice_user(user_id=user_id, context=context)

    if requested in dev_only_providers and not allowed_dev_user:
        effective = public_provider if public_provider not in dev_only_providers else "null"
        return effective, {
            "requested_provider": requested,
            "effective_provider": effective,
            "dev_voice_applied": False,
            "dev_voice_blocked": True,
        }

    if requested:
        return requested, {
            "requested_provider": requested,
            "effective_provider": requested,
            "dev_voice_applied": bool(requested in dev_only_providers and allowed_dev_user),
            "dev_voice_blocked": False,
        }

    effective = public_provider if (public_provider not in dev_only_providers or allowed_dev_user) else "null"
    return effective, {
        "requested_provider": None,
        "effective_provider": effective,
        "dev_voice_applied": bool(effective in dev_only_providers and allowed_dev_user),
        "dev_voice_blocked": bool(effective in dev_only_providers and not allowed_dev_user),
    }


def get_secure_data_pipeline():
    """
    Lazily load secure pipeline dependencies.

    SQLAlchemy import/initialization can be slow on some environments; defer it
    until ingestion/feedback endpoints are actually used.
    """
    global _secure_data_pipeline
    if _secure_data_pipeline is None:
        from services.secure_data_pipeline import SecureDataPipeline

        _secure_data_pipeline = SecureDataPipeline()
        _secure_data_pipeline.initialize()

    return _secure_data_pipeline


# MARK: - Lifespan Management

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan management."""
    # Startup
    logger.info("Starting MedBuddy API server...")

    # Initialize services (would load models, connect to DB, etc.)
    foundation_health = await foundation_gateway.health()
    logger.info(
        "Foundation gateway status: enabled=%s ready=%s status=%s",
        foundation_health.get("enabled"),
        foundation_health.get("ready"),
        foundation_health.get("status"),
    )

    yield

    # Shutdown
    logger.info("Shutting down MedBuddy API server...")
    # await cleanup_services()


# MARK: - FastAPI App

app = FastAPI(
    title="MedBuddy API",
    description="Healthcare AI Assistant API for medication management and drug interactions",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(medication_scan_router)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# OAuth2 for authentication
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token", auto_error=False)


# MARK: - Pydantic Models

class UserProfile(BaseModel):
    """User profile information."""
    user_id: str
    email: str
    first_name: str
    last_name: str
    date_of_birth: Optional[str] = None
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    diagnosis_codes: List[str] = []
    allergies: List[str] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Medication(BaseModel):
    """Medication model."""
    id: str
    name: str
    generic_name: str
    dosage: str
    dosage_unit: str
    frequency: str
    route: str
    start_date: str
    end_date: Optional[str] = None
    as_needed: bool = False
    indication: Optional[str] = None
    is_active: bool = True


class MedicationLog(BaseModel):
    """Medication log entry."""
    id: str
    medication_id: str
    scheduled_time: datetime
    actual_time: Optional[datetime] = None
    status: str  # taken, skipped, missed
    notes: Optional[str] = None


class DrugInteraction(BaseModel):
    """Drug-drug interaction result."""
    drug_a: str
    drug_b: str
    severity: str  # major, moderate, minor, contraindicated
    description: str
    mechanism: Optional[str] = None
    clinical_effects: Optional[str] = None
    management: Optional[str] = None


class AssistantQuery(BaseModel):
    """Query for AI assistant."""
    query: str
    user_id: Optional[str] = None
    include_context: bool = True
    voice_profile: Optional[str] = None
    speech_provider: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)


class AssistantResponse(BaseModel):
    """Response from AI assistant."""
    text: str
    ddi_warnings: List[DrugInteraction] = []
    relevant_medications: List[str] = []
    confidence_score: float = 1.0
    interaction_id: Optional[str] = None
    response_source: Optional[str] = None
    safety: Dict[str, Any] = Field(default_factory=dict)
    eve: Dict[str, Any] = Field(default_factory=dict)
    clarification: Optional[Dict[str, Any]] = None


class PillIdentificationRequest(BaseModel):
    """Request for pill identification."""
    image_base64: str
    user_id: Optional[str] = None


class PillIdentificationResult(BaseModel):
    """Result of pill identification."""
    identified: bool
    drug_name: Optional[str] = None
    generic_name: Optional[str] = None
    confidence: float
    alternatives: List[dict] = []


class ReminderSettings(BaseModel):
    """User reminder settings."""
    user_id: str
    medication_id: str
    times: List[str]  # HH:MM format
    sound_name: str = "default"
    use_vibration: bool = True
    enabled: bool = True


class InteractionMatrixRequest(BaseModel):
    medications: List[str]
    include_external: bool = False


class VoiceTranscriptionRequest(BaseModel):
    transcript_hint: str
    provider: str = "ai_toolkit"
    language: str = "en-US"


class VoiceTranscriptionResponse(BaseModel):
    text: str
    confidence: float = 0.0
    provider: str
    timestamp: str


class VoiceSynthesisRequest(BaseModel):
    text: str
    voice_profile: str
    provider: str = "ai_toolkit"


class VoiceSynthesisResponse(BaseModel):
    audio_base64: Optional[str] = None
    audio_url: Optional[str] = None
    format: str = "wav"
    voice_profile: str
    provider: str
    duration_seconds: float
    timestamp: str


class EHRConnectRequest(BaseModel):
    user_id: Optional[str] = None
    redirect_uri: Optional[str] = None


class EHRConnectionResponse(BaseModel):
    provider: str
    authorized: bool
    accessToken: Optional[str] = None
    patientID: Optional[str] = None
    patientDisplayName: Optional[str] = None
    expiresAt: Optional[str] = None


class EHRPatientResponse(BaseModel):
    id: str
    full_name: Optional[str] = None
    birth_date: Optional[str] = None
    gender: Optional[str] = None


class EHRConditionResponse(BaseModel):
    id: str
    code: str
    display: str
    system: Optional[str] = None
    recorded_date: Optional[str] = None


class AppDataIngestRequest(BaseModel):
    user_id: str
    event_type: str
    payload: Dict[str, Any]
    source: str = "ios-app"
    schema_version: str = "1.0"


class AppDataIngestResponse(BaseModel):
    event_id: str
    user_hash: str
    checksum_sha256: str
    stored_at: str


class FoundationModelQueryRequest(BaseModel):
    prompt: str
    user_id: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)


class FoundationModelQueryResponse(BaseModel):
    interaction_id: str
    text: str
    confidence: float
    source: str
    used_gateway: bool
    safety: Dict[str, Any] = Field(default_factory=dict)
    eve: Dict[str, Any] = Field(default_factory=dict)
    clarification: Optional[Dict[str, Any]] = None


class VoiceAssistantQueryRequest(BaseModel):
    audio_base64: Optional[str] = None
    mime_type: str = "audio/m4a"
    user_id: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)
    voice_profile: Optional[str] = None
    speech_provider: Optional[str] = None
    voice_speed: float = 1.0
    return_audio_base64: bool = False


class VoiceAssistantQueryResponse(BaseModel):
    text: str
    audio_url: Optional[str] = None
    audio_base64: Optional[str] = None
    safety: Dict[str, Any] = Field(default_factory=dict)
    eve: Dict[str, Any] = Field(default_factory=dict)
    clarification: Optional[Dict[str, Any]] = None
    transcript: Optional[str] = None
    voice: Dict[str, Any] = Field(default_factory=dict)


class FoundationModelFeedbackRequest(BaseModel):
    interaction_id: str
    user_id: Optional[str] = None
    rating: int = Field(ge=1, le=5)
    correction: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


# MARK: - Health Check

@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "version": "1.0.0"
    }


# MARK: - Authentication Endpoints

@app.post("/api/v1/auth/register")
async def register_user(profile: UserProfile):
    """Register a new user (via Apple Sign-In / Face ID)."""
    # In production: validate Apple ID token and create user
    return {
        "message": "User registered successfully",
        "user_id": profile.user_id
    }


@app.post("/api/v1/auth/login")
async def login_user(apple_id_token: str):
    """Authenticate user via Apple Sign-In."""
    # In production: validate Apple ID token
    return {
        "access_token": "jwt_token_here",
        "token_type": "bearer",
        "expires_in": 3600
    }


# MARK: - User Profile Endpoints

@app.get("/api/v1/profile/{user_id}")
async def get_user_profile(user_id: str, token: str = Depends(oauth2_scheme)):
    """Get user profile."""
    # In production: fetch from database
    return {
        "user_id": user_id,
        "email": "user@example.com",
        "first_name": "John",
        "last_name": "Doe"
    }


@app.put("/api/v1/profile/{user_id}")
async def update_user_profile(user_id: str, profile: UserProfile):
    """Update user profile."""
    return {"message": "Profile updated successfully"}


# MARK: - EHR / FHIR Endpoints

@app.post("/api/v1/ehr/{provider}/connect", response_model=EHRConnectionResponse)
async def connect_ehr_provider(provider: str, request: EHRConnectRequest):
    """
    Connect to an external EHR provider (Epic, Cerner, etc.).
    """
    _ = request.redirect_uri
    session = await ehr_sync_service.connect(provider=provider, user_id=request.user_id)
    return EHRConnectionResponse(**session)


@app.get("/api/v1/ehr/{provider}/patient", response_model=EHRPatientResponse)
async def get_ehr_patient(provider: str, patient_id: Optional[str] = Query(default=None)):
    """
    Retrieve patient summary from EHR/FHIR endpoint.
    """
    patient = await ehr_sync_service.get_patient(provider=provider, patient_id=patient_id)
    return EHRPatientResponse(**patient)


@app.get("/api/v1/ehr/{provider}/conditions", response_model=List[EHRConditionResponse])
async def get_ehr_conditions(provider: str, patient_id: str = Query(...)):
    """
    Retrieve condition resources (diagnosis codes) from EHR/FHIR endpoint.
    """
    conditions = await ehr_sync_service.get_conditions(provider=provider, patient_id=patient_id)
    return [EHRConditionResponse(**condition) for condition in conditions]


# MARK: - Medication Endpoints

@app.get("/api/v1/medications/{user_id}")
async def get_user_medications(user_id: str) -> List[Medication]:
    """Get all medications for a user."""
    # In production: fetch from database
    return []


@app.post("/api/v1/medications")
async def add_medication(medication: Medication):
    """Add a new medication to user's list."""
    return {"message": "Medication added", "id": medication.id}


@app.put("/api/v1/medications/{medication_id}")
async def update_medication(medication_id: str, medication: Medication):
    """Update medication details."""
    return {"message": "Medication updated"}


@app.delete("/api/v1/medications/{medication_id}")
async def delete_medication(medication_id: str):
    """Remove a medication."""
    return {"message": "Medication deleted"}


# MARK: - Drug Interaction Endpoints

@app.post("/api/v1/interactions/check")
async def check_drug_interactions(medications: List[str]) -> List[DrugInteraction]:
    """
    Check for drug-drug interactions among a list of medications.
    This endpoint uses the knowledge-base service and optional external enrichment.
    """
    interactions = await knowledge_base_service.check_interactions(medications, include_external=True)
    return [
        DrugInteraction(
            drug_a=i.get("drug_a", ""),
            drug_b=i.get("drug_b", ""),
            severity=i.get("severity", "moderate"),
            description=i.get("description", "Potential interaction detected."),
            mechanism=i.get("mechanism"),
            clinical_effects=i.get("clinical_effects"),
            management=i.get("management"),
        )
        for i in interactions
    ]


@app.get("/api/v1/interactions/{drug_name}")
async def get_drug_interactions(drug_name: str) -> List[DrugInteraction]:
    """Get all known interactions for a specific drug."""
    entries = knowledge_base_service.get_drug_interactions(drug_name, limit=50)
    return [
        DrugInteraction(
            drug_a=drug_name,
            drug_b=entry.get("drug", ""),
            severity=entry.get("severity", "moderate"),
            description=entry.get("mechanism", "Potential interaction identified."),
            mechanism=entry.get("interaction_type"),
            clinical_effects=entry.get("mechanism"),
            management="Consult your clinician/pharmacist before changing medications.",
        )
        for entry in entries
    ]


@app.post("/api/v1/interactions/matrix")
async def get_interaction_matrix(request: InteractionMatrixRequest) -> dict:
    """
    Generate a pairwise interaction matrix for a medication set.

    This supports safety dashboards and profile-level risk summaries.
    """
    return await knowledge_base_service.build_interaction_matrix(
        medications=request.medications,
        include_external=request.include_external,
    )


# MARK: - AI Assistant Endpoints

@app.post("/api/v1/assistant/query")
async def query_assistant(request: AssistantQuery) -> AssistantResponse:
    """
    Query the MedBuddy AI assistant.
    This is the main endpoint for voice/text interactions.
    """
    eve_context: Dict[str, Any] = dict(request.context or {})
    eve_context.setdefault("include_context", request.include_context)
    if request.voice_profile is not None:
        eve_context.setdefault("voice_profile", request.voice_profile)
    if request.speech_provider is not None:
        eve_context.setdefault("speech_provider", request.speech_provider)
    eve_context.setdefault("_endpoint", "assistant.query")

    result = await eve_agent.handle(
        query=request.query,
        user_id=request.user_id,
        context=eve_context,
    )

    return AssistantResponse(
        text=str(result.get("text") or ""),
        confidence_score=float(result.get("confidence", 0.0)),
        interaction_id=result.get("interaction_id"),
        response_source=result.get("source", "eve_agent"),
        safety=result.get("safety", {}),
        eve=result.get("eve", {}),
        clarification=result.get("clarification"),
    )


@app.post("/api/v1/assistant/speak")
async def generate_speech(
    text: str,
    voice_profile: str = "eve",
    speech_provider: Optional[str] = None,
    user_id: Optional[str] = None,
    speed: float = 1.0,
    return_audio_base64: bool = False,
):
    """
    Convert EVE text to speech using the selected voice profile/provider.
    Returns URL and optional base64 for playback.
    """
    effective_provider, provider_meta = _resolve_effective_speech_provider(
        requested_provider=speech_provider,
        user_id=user_id,
        context={},
    )
    tts_payload = await tts_service.synthesize_eve(
        text,
        voice_profile=voice_profile,
        provider_name=effective_provider,
        speed=speed,
    )
    audio_url: str | None = None
    audio_base64_out: str | None = None
    if tts_payload.get("audio_available"):
        cache_key = str(tts_payload.get("cache_key"))
        audio_url = f"/api/v1/voice/tts/{cache_key}.mp3"
        if return_audio_base64 and tts_payload.get("audio_bytes"):
            audio_base64_out = base64.b64encode(tts_payload["audio_bytes"]).decode("utf-8")

    return {
        "text": text,
        "audio_url": audio_url,
        "audio_base64": audio_base64_out,
        "voice_profile": tts_payload.get("voice_profile", voice_profile),
        "voice": tts_payload.get("voice"),
        "voice_id": tts_payload.get("voice_id"),
        "voice_source": tts_payload.get("voice_source"),
        "provider": tts_payload.get("provider"),
        "provider_meta": provider_meta,
        "audio_available": bool(tts_payload.get("audio_available", False)),
        "cache_hit": bool(tts_payload.get("cache_hit", False)),
    }


# MARK: - Voice AI Toolkit Endpoints

@app.post("/api/v1/voice/transcribe", response_model=VoiceTranscriptionResponse)
async def transcribe_with_voice_ai_toolkit(request: VoiceTranscriptionRequest):
    """
    Refine/normalize transcript text.

    This endpoint is intentionally provider-agnostic and currently routes to
    VoiceAIToolkitService scaffolding.
    """
    result = await voice_toolkit_service.refine_transcript(
        transcript_hint=request.transcript_hint,
        provider=request.provider,
        language=request.language,
    )
    return VoiceTranscriptionResponse(**result)


@app.post("/api/v1/voice/synthesize", response_model=VoiceSynthesisResponse)
async def synthesize_with_voice_ai_toolkit(request: VoiceSynthesisRequest):
    """
    Generate TTS payload metadata for app playback.

    In production this should return either signed audio URLs or encrypted audio blobs.
    """
    result = await voice_toolkit_service.synthesize_speech(
        text=request.text,
        voice_profile=request.voice_profile,
        provider=request.provider,
    )
    return VoiceSynthesisResponse(**result)


# MARK: - Voice Query Endpoint (STT -> EVE -> TTS)

@app.post("/api/v1/assistant/voice_query", response_model=VoiceAssistantQueryResponse)
async def assistant_voice_query(request: Request) -> VoiceAssistantQueryResponse:
    """
    Voice query endpoint for iOS:
    1) Transcribe audio -> text
    2) Route text through EVE orchestration + guardrails
    3) Synthesize final safe text response to audio (Essence voice profile metadata)
    """
    try:
        content_type = request.headers.get("content-type", "").lower()

        audio_bytes: bytes | None = None
        mime_type = "audio/m4a"
        user_id: str | None = None
        context: Dict[str, Any] = {}
        voice_profile: str | None = None
        speech_provider: str | None = None
        voice_speed: float = 1.0
        return_audio_base64 = False

        if "multipart/form-data" in content_type:
            form = await request.form()
            uploaded = form.get("audio")
            if uploaded is not None and hasattr(uploaded, "read"):
                audio_bytes = await uploaded.read()
                mime_type = str(getattr(uploaded, "content_type", None) or form.get("mime_type") or mime_type)
            elif isinstance(form.get("audio_base64"), str):
                encoded = str(form.get("audio_base64") or "").strip()
                if encoded:
                    try:
                        audio_bytes = base64.b64decode(encoded)
                    except Exception as exc:
                        raise HTTPException(status_code=400, detail=f"Invalid base64 audio payload: {exc}") from exc

            if form.get("mime_type"):
                mime_type = str(form.get("mime_type"))
            if form.get("user_id"):
                user_id = str(form.get("user_id"))
            if form.get("voice_profile"):
                voice_profile = str(form.get("voice_profile"))
            if form.get("speech_provider"):
                speech_provider = str(form.get("speech_provider"))
            if form.get("voice_speed"):
                try:
                    voice_speed = float(form.get("voice_speed"))
                except Exception:
                    voice_speed = 1.0
            if form.get("return_audio_base64"):
                return_audio_base64 = str(form.get("return_audio_base64")).lower() in {"1", "true", "yes", "on"}
            if form.get("context"):
                try:
                    parsed_context = json.loads(str(form.get("context")))
                    if isinstance(parsed_context, dict):
                        context = parsed_context
                except Exception:
                    context = {}
        else:
            try:
                request_json = await request.json()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc

            payload = VoiceAssistantQueryRequest(**request_json)
            if payload.audio_base64:
                try:
                    audio_bytes = base64.b64decode(payload.audio_base64)
                except Exception as exc:
                    raise HTTPException(status_code=400, detail=f"Invalid base64 audio payload: {exc}") from exc
            mime_type = payload.mime_type
            user_id = payload.user_id
            context = payload.context
            voice_profile = payload.voice_profile
            speech_provider = payload.speech_provider
            voice_speed = payload.voice_speed
            return_audio_base64 = payload.return_audio_base64

        if not audio_bytes:
            raise HTTPException(status_code=400, detail="No audio payload provided.")

        try:
            transcript = await stt_service.transcribe(audio_bytes=audio_bytes, mime_type=mime_type)
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Transcription failed: {exc}") from exc

        eve_context = dict(context or {})
        if voice_profile is not None:
            eve_context.setdefault("voice_profile", voice_profile)
        if speech_provider is not None:
            eve_context.setdefault("speech_provider", speech_provider)
        eve_context.setdefault("_endpoint", "assistant.voice_query")
        result = await eve_agent.handle(query=transcript, user_id=user_id, context=eve_context)
        safe_text = str(result.get("text") or "")

        resolved_voice_profile = str(voice_profile or eve_context.get("voice_profile") or "eve")
        requested_provider = (
            str(speech_provider or eve_context.get("speech_provider") or "").strip() or None
        )
        resolved_speech_provider, provider_meta = _resolve_effective_speech_provider(
            requested_provider=requested_provider,
            user_id=user_id,
            context=eve_context,
        )
        tts_payload = await tts_service.synthesize_eve(
            safe_text,
            voice_profile=resolved_voice_profile,
            provider_name=resolved_speech_provider,
            speed=voice_speed,
        )
        audio_url: str | None = None
        audio_base64_out: str | None = None

        if tts_payload.get("audio_available"):
            cache_key = str(tts_payload.get("cache_key"))
            audio_url = f"/api/v1/voice/tts/{cache_key}.mp3"
            if return_audio_base64 and tts_payload.get("audio_bytes"):
                audio_base64_out = base64.b64encode(tts_payload["audio_bytes"]).decode("utf-8")

        return VoiceAssistantQueryResponse(
            text=safe_text,
            audio_url=audio_url,
            audio_base64=audio_base64_out,
            safety=result.get("safety", {}),
            eve=result.get("eve", {}),
            clarification=result.get("clarification"),
            transcript=transcript,
            voice={
                "requested_profile": resolved_voice_profile,
                "name": tts_payload.get("voice", "Essence"),
                "voice_id": tts_payload.get("voice_id", "117"),
                "voice_source": tts_payload.get("voice_source", "provider_default"),
                "model_group_id": tts_payload.get("model_group_id", "206"),
                "language": tts_payload.get("language", "English"),
                "provider": tts_payload.get("provider", os.getenv("TTS_PROVIDER", "null")),
                "provider_meta": provider_meta,
                "cache_hit": bool(tts_payload.get("cache_hit", False)),
                "audio_available": bool(tts_payload.get("audio_available", False)),
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("assistant_voice_query_unhandled_error")
        raise HTTPException(status_code=500, detail=f"Voice query failed: {exc}") from exc


@app.get("/api/v1/voice/tts/{cache_key}.mp3")
async def get_tts_audio(cache_key: str):
    """Serve cached TTS audio payloads by cache key."""
    if not cache_key or len(cache_key) != 64 or any(ch not in "0123456789abcdef" for ch in cache_key.lower()):
        raise HTTPException(status_code=400, detail="Invalid cache key format.")

    path = tts_service.cache_path(cache_key)
    if not path.exists() or path.stat().st_size == 0:
        raise HTTPException(status_code=404, detail="Audio not found.")

    return FileResponse(path=path, media_type="audio/mpeg", filename=f"{cache_key}.mp3")


# MARK: - Pill Identification Endpoints

# Import pill identification service
try:
    from services.pill_identification_service import (
        get_pill_service,
        result_to_dict,
        PillIdentificationService
    )
    HAS_PILL_SERVICE = True
except ImportError:
    HAS_PILL_SERVICE = False


class PillCharacteristicsResponse(BaseModel):
    """Extracted pill characteristics."""
    primary_color: str
    secondary_color: Optional[str] = None
    shape: str
    size_mm: float
    imprint_front: Optional[str] = None
    imprint_back: Optional[str] = None
    scoring: str
    coating: bool
    specks: bool


class PillMatchResponse(BaseModel):
    """A matched pill from database."""
    ndc_code: str
    drug_name: str
    generic_name: str
    manufacturer: str
    strength: str
    imprint: str
    color: str
    shape: str
    size_mm: float
    image_url: Optional[str] = None
    dea_schedule: Optional[str] = None
    match_score: float


class EnhancedPillIdentificationResult(BaseModel):
    """Enhanced result of pill identification."""
    identified: bool
    primary_match: Optional[PillMatchResponse] = None
    alternative_matches: List[PillMatchResponse] = []
    extracted_characteristics: PillCharacteristicsResponse
    warnings: List[str] = []
    confidence: float


class ManualPillSearchRequest(BaseModel):
    """Request for manual pill search by characteristics."""
    color: Optional[str] = None
    shape: Optional[str] = None
    imprint: Optional[str] = None
    size_mm: Optional[float] = None


@app.post("/api/v1/pills/identify")
async def identify_pill(request: PillIdentificationRequest) -> dict:
    """
    Identify a medication from an image.

    Analyzes the pill image to extract:
    - Color (primary and secondary)
    - Shape (round, oval, capsule, etc.)
    - Size in millimeters
    - Imprint (numbers, letters, logos)

    Returns matched medications from database with confidence scores.
    """
    if HAS_PILL_SERVICE:
        service = get_pill_service()
        result = service.identify_from_base64(request.image_base64)
        return result_to_dict(result)
    else:
        # Fallback response when service not available
        return {
            "identified": True,
            "primary_match": {
                "ndc_code": "00071-0155-23",
                "drug_name": "Lisinopril",
                "generic_name": "lisinopril",
                "manufacturer": "Pfizer",
                "strength": "10 mg",
                "imprint": "PD 155",
                "color": "pink",
                "shape": "round",
                "size_mm": 8.0,
                "image_url": None,
                "dea_schedule": None,
                "match_score": 0.92
            },
            "alternative_matches": [
                {
                    "ndc_code": "00093-7180-01",
                    "drug_name": "Metformin HCl",
                    "generic_name": "metformin",
                    "manufacturer": "Teva",
                    "strength": "500 mg",
                    "imprint": "93 7180",
                    "color": "white",
                    "shape": "round",
                    "size_mm": 11.0,
                    "image_url": None,
                    "dea_schedule": None,
                    "match_score": 0.45
                }
            ],
            "extracted_characteristics": {
                "primary_color": "pink",
                "secondary_color": None,
                "shape": "round",
                "size_mm": 8.0,
                "imprint_front": "PD 155",
                "imprint_back": None,
                "scoring": "single",
                "coating": True,
                "specks": False
            },
            "warnings": [],
            "confidence": 0.92
        }


@app.post("/api/v1/pills/search")
async def search_pills_by_characteristics(request: ManualPillSearchRequest) -> List[dict]:
    """
    Search for pills by manually entered characteristics.

    Allows users to search without an image by entering:
    - Color (white, pink, blue, etc.)
    - Shape (round, oval, capsule, etc.)
    - Imprint text (numbers/letters on the pill)
    - Size in millimeters
    """
    if HAS_PILL_SERVICE:
        service = get_pill_service()
        matches = service.search_by_characteristics(
            color=request.color,
            shape=request.shape,
            imprint=request.imprint,
            size_mm=request.size_mm
        )
        return [
            {
                "ndc_code": m.ndc_code,
                "drug_name": m.drug_name,
                "generic_name": m.generic_name,
                "manufacturer": m.manufacturer,
                "strength": m.strength,
                "imprint": m.imprint,
                "color": m.color,
                "shape": m.shape,
                "size_mm": m.size_mm,
                "image_url": m.image_url,
                "dea_schedule": m.dea_schedule,
                "match_score": m.match_score
            }
            for m in matches
        ]
    else:
        # Fallback sample data
        return [
            {
                "ndc_code": "00071-0155-23",
                "drug_name": "Lisinopril",
                "generic_name": "lisinopril",
                "manufacturer": "Pfizer",
                "strength": "10 mg",
                "imprint": "PD 155",
                "color": request.color or "pink",
                "shape": request.shape or "round",
                "size_mm": request.size_mm or 8.0,
                "image_url": None,
                "dea_schedule": None,
                "match_score": 0.85
            }
        ]


@app.get("/api/v1/pills/dataset/status")
async def get_pill_dataset_status() -> dict:
    """
    Return pill dataset readiness and coverage stats.

    Use this endpoint to confirm the backend is using the compiled dataset
    instead of the small embedded development sample.
    """
    if HAS_PILL_SERVICE:
        service = get_pill_service()
        return {
            "ready": True,
            **service.dataset_status(),
        }
    return {
        "ready": False,
        "reason": "pill_service_unavailable",
    }


@app.get("/api/v1/pills/colors")
async def get_available_colors() -> List[str]:
    """Get list of standard pill colors for search."""
    return [
        "white", "off-white", "beige", "yellow", "orange",
        "pink", "red", "purple", "blue", "green",
        "brown", "tan", "gray", "black", "turquoise",
        "maroon", "gold", "clear"
    ]


@app.get("/api/v1/pills/shapes")
async def get_available_shapes() -> List[str]:
    """Get list of standard pill shapes for search."""
    return [
        "round", "oval", "capsule", "oblong", "rectangle",
        "square", "triangle", "diamond", "pentagon", "hexagon",
        "octagon", "semi-circle", "tear", "bullet", "barrel"
    ]


# MARK: - Medication Bottle Scanning Endpoints

class BottleScanRequest(BaseModel):
    """Request for bottle/label scanning."""
    image_base64: str
    user_id: Optional[str] = None


class BottleScanResult(BaseModel):
    """Result from bottle/label scan."""
    identified: bool
    medication: Optional[dict] = None
    confidence: float
    warnings: List[str] = []
    raw_text: Optional[str] = None


@app.post("/api/v1/medications/scan/bottle")
async def scan_medication_bottle(request: BottleScanRequest) -> dict:
    """
    Scan a medication bottle or prescription label.

    Uses OCR and AI to extract:
    - Medication name
    - Dosage and strength
    - NDC code
    - Prescription details
    - Manufacturer information
    - Expiration date
    - Instructions

    Returns identified medication with confidence score.
    """
    # In production: Use Vision API for OCR, then match against drug database
    # For now, return sample response

    return {
        "identified": True,
        "medication": {
            "name": "Lisinopril",
            "generic_name": "lisinopril",
            "manufacturer": "Pfizer",
            "ndc_code": "00071-0155-23",
            "strength": "10 mg",
            "form": "Tablet",
            "route": "Oral",
            "quantity": 30,
            "refills_remaining": 2,
            "prescriber": "Dr. Smith",
            "pharmacy": "CVS Pharmacy",
            "rx_number": "RX-7891234",
            "fill_date": "2026-01-15",
            "expiration_date": "2027-01-15",
            "instructions": "Take one tablet by mouth once daily",
            "image_url": None,
            "dea_schedule": None,
            "confidence": 0.95
        },
        "confidence": 0.95,
        "warnings": [],
        "raw_text": "LISINOPRIL 10 MG TABLETS\nTake one tablet by mouth once daily\nQty: 30 tablets\nRefills: 2 remaining"
    }


class BarcodeLookupRequest(BaseModel):
    """Request for barcode/NDC lookup."""
    barcode: str
    user_id: Optional[str] = None


@app.post("/api/v1/medications/lookup/barcode")
async def lookup_medication_barcode(request: BarcodeLookupRequest) -> dict:
    """
    Look up a medication by barcode (UPC, NDC, or QR code).

    Supports:
    - UPC codes on OTC medications
    - NDC codes on prescription medications
    - QR codes with drug information
    - GS1 DataMatrix codes

    Returns matched medication details.
    """
    barcode = request.barcode.strip()

    # Sample medication database lookup
    # In production: query NDC database, RxNorm, OpenFDA

    barcode_database = {
        "00071015523": {
            "name": "Lisinopril",
            "generic_name": "lisinopril",
            "manufacturer": "Pfizer",
            "ndc_code": "00071-0155-23",
            "strength": "10 mg",
            "form": "Tablet",
            "route": "Oral",
            "image_url": None,
            "dea_schedule": None,
            "confidence": 1.0
        },
        "300450402013": {
            "name": "Tylenol Extra Strength",
            "generic_name": "acetaminophen",
            "manufacturer": "Johnson & Johnson",
            "ndc_code": "30045-0402-13",
            "strength": "500 mg",
            "form": "Caplet",
            "route": "Oral",
            "image_url": None,
            "dea_schedule": None,
            "confidence": 1.0
        },
        "312547474184": {
            "name": "Advil Liqui-Gels",
            "generic_name": "ibuprofen",
            "manufacturer": "Pfizer Consumer Healthcare",
            "ndc_code": "31254-7474-84",
            "strength": "200 mg",
            "form": "Liquid-filled capsule",
            "route": "Oral",
            "image_url": None,
            "dea_schedule": None,
            "confidence": 1.0
        }
    }

    # Clean barcode (remove dashes, spaces)
    clean_barcode = barcode.replace("-", "").replace(" ", "")

    if clean_barcode in barcode_database:
        return {
            "found": True,
            "medication": barcode_database[clean_barcode],
            "warnings": []
        }

    # Try to match partial NDC codes
    for stored_code, med_info in barcode_database.items():
        if clean_barcode in stored_code or stored_code in clean_barcode:
            return {
                "found": True,
                "medication": med_info,
                "warnings": ["Partial barcode match - verify medication"]
            }

    return {
        "found": False,
        "medication": None,
        "warnings": [
            "Barcode not found in database",
            "Try scanning the NDC code directly",
            "Consult pharmacist for verification"
        ]
    }


@app.get("/api/v1/medications/lookup/ndc/{ndc_code}")
async def lookup_ndc_code(ndc_code: str) -> dict:
    """
    Look up medication by NDC (National Drug Code).

    NDC format: 11-digit code in format XXXXX-XXXX-XX
    """
    # Clean the NDC code
    clean_ndc = ndc_code.replace("-", "")

    # Sample NDC database
    ndc_database = {
        "00071015523": {
            "name": "Lisinopril",
            "generic_name": "lisinopril",
            "manufacturer": "Pfizer",
            "strength": "10 mg",
            "form": "Tablet",
            "route": "Oral",
            "package_size": "100 tablets",
            "labeler": "Pfizer Inc",
            "active_ingredients": [
                {"name": "lisinopril", "strength": "10 mg"}
            ],
            "inactive_ingredients": [
                "calcium phosphate", "magnesium stearate",
                "mannitol", "starch"
            ]
        },
        "00093718001": {
            "name": "Metformin HCl",
            "generic_name": "metformin hydrochloride",
            "manufacturer": "Teva Pharmaceuticals",
            "strength": "500 mg",
            "form": "Tablet",
            "route": "Oral",
            "package_size": "100 tablets",
            "labeler": "Teva Pharmaceuticals USA",
            "active_ingredients": [
                {"name": "metformin hydrochloride", "strength": "500 mg"}
            ]
        }
    }

    if clean_ndc in ndc_database:
        return {
            "found": True,
            "ndc_code": ndc_code,
            "medication": ndc_database[clean_ndc]
        }

    return {
        "found": False,
        "ndc_code": ndc_code,
        "medication": None,
        "message": "NDC code not found in database"
    }


# MARK: - Reminder Endpoints

@app.get("/api/v1/reminders/{user_id}")
async def get_reminders(user_id: str) -> List[ReminderSettings]:
    """Get all reminders for a user."""
    return []


@app.post("/api/v1/reminders")
async def create_reminder(reminder: ReminderSettings):
    """Create a new medication reminder."""
    return {"message": "Reminder created"}


@app.put("/api/v1/reminders/{reminder_id}")
async def update_reminder(reminder_id: str, reminder: ReminderSettings):
    """Update reminder settings."""
    return {"message": "Reminder updated"}


@app.delete("/api/v1/reminders/{reminder_id}")
async def delete_reminder(reminder_id: str):
    """Delete a reminder."""
    return {"message": "Reminder deleted"}


# MARK: - Medication Logging Endpoints

@app.post("/api/v1/logs")
async def log_medication(log: MedicationLog):
    """Log a medication dose."""
    return {"message": "Dose logged", "id": log.id}


@app.get("/api/v1/logs/{user_id}")
async def get_medication_logs(
    user_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None
) -> List[MedicationLog]:
    """Get medication logs for a user within date range."""
    return []


@app.get("/api/v1/logs/{user_id}/adherence")
async def get_adherence_stats(user_id: str, days: int = 30):
    """Get medication adherence statistics."""
    return {
        "adherence_rate": 0.85,
        "total_doses": 90,
        "taken": 76,
        "missed": 10,
        "skipped": 4,
        "period_days": days
    }


# MARK: - Drug Information Endpoints

@app.get("/api/v1/drugs/search")
async def search_drugs(query: str, limit: int = 10):
    """Search for drugs by name."""
    return knowledge_base_service.search_drugs(query=query, limit=limit)


@app.get("/api/v1/drugs/{drug_name}")
async def get_drug_info(drug_name: str):
    """Get detailed information about a drug."""
    return await knowledge_base_service.get_drug_info(drug_name)


@app.get("/api/v1/drugs/{drug_name}/trials")
async def get_drug_trials(drug_name: str, limit: int = 5):
    """Get investigational/clinical trial records for a drug (when enabled)."""
    trials = await knowledge_base_service.get_clinical_trials(drug_name=drug_name, limit=limit)
    return {"drug_name": drug_name, "count": len(trials), "results": trials}


@app.get("/api/v1/kb/status")
async def knowledge_base_status():
    """Knowledge-base readiness and integration status."""
    return knowledge_base_service.status()


@app.get("/api/v1/kb/clinpgx/status")
async def clinpgx_status():
    """ClinPGx/CPIC knowledge readiness and artifact status."""
    return knowledge_base_service.clinpgx.status()


@app.get("/api/v1/kb/clinpgx/search")
async def clinpgx_search(
    drug_name: Optional[str] = Query(default=None),
    gene_symbol: Optional[str] = Query(default=None),
    include_provisional: bool = Query(default=True),
    limit: int = Query(default=10, ge=1, le=100),
):
    """Search local ClinPGx/CPIC published and provisional guideline pairs."""
    return knowledge_base_service.search_clinpgx_guidelines(
        drug_name=drug_name,
        gene_symbol=gene_symbol,
        include_provisional=include_provisional,
        limit=limit,
    )


@app.get("/api/v1/kb/clinpgx/guidance")
async def clinpgx_guidance(
    drug_name: Optional[str] = Query(default=None),
    gene_symbol: Optional[str] = Query(default=None),
    include_provisional: bool = Query(default=True),
    include_live: bool = Query(default=True),
    limit: int = Query(default=8, ge=1, le=20),
):
    """Return local ClinPGx/CPIC guidance with optional live clinical annotation enrichment."""
    return await knowledge_base_service.get_clinpgx_guidance(
        drug_name=drug_name,
        gene_symbol=gene_symbol,
        include_provisional=include_provisional,
        include_live=include_live,
        limit=limit,
    )


@app.get("/api/v1/kb/pubchem/status")
async def pubchem_status():
    """PubChem chemistry lookup availability."""
    return {
        "enabled": knowledge_base_service.pubchem.enabled,
        "base_url": knowledge_base_service.pubchem.base_url,
        "max_synonyms": knowledge_base_service.pubchem.max_synonyms,
        "source": "pubchem",
    }


@app.get("/api/v1/kb/pubchem/search")
async def pubchem_search(
    query: str = Query(..., min_length=1),
    limit: int = Query(default=5, ge=1, le=10),
):
    """Search PubChem compounds by name through PUG REST."""
    return await knowledge_base_service.search_pubchem_compounds(query=query, limit=limit)


@app.get("/api/v1/kb/pubchem/compound")
async def pubchem_compound(query: str = Query(..., min_length=1)):
    """Resolve a PubChem compound profile by name or CID."""
    compound = await knowledge_base_service.get_pubchem_compound(query)
    if not compound:
        raise HTTPException(status_code=404, detail="PubChem compound not found")
    return compound


# MARK: - App Data Ingestion Endpoints

@app.post("/api/v1/data/ingest", response_model=AppDataIngestResponse)
async def ingest_app_data(request: AppDataIngestRequest):
    """
    Ingest app events into secure storage pipeline.

    This is the primary app -> database pathway scaffold.
    """
    pipeline = get_secure_data_pipeline()
    result = pipeline.ingest_app_event(
        user_id=request.user_id,
        event_type=request.event_type,
        payload=request.payload,
        source=request.source,
        schema_version=request.schema_version,
    )
    return AppDataIngestResponse(**result)


# MARK: - Foundation Model Endpoints (Legacy Path + EVE Aliases)

@app.get("/api/v1/model/jarvis/health")
async def legacy_model_health():
    """Legacy health path; returns EVE orchestrator + model gateway status."""
    return await eve_model_health()


@app.post("/api/v1/model/jarvis/query", response_model=FoundationModelQueryResponse)
async def legacy_model_query(request: FoundationModelQueryRequest):
    """Legacy query path; EVE orchestration is always enforced."""
    gateway_context: Dict[str, Any] = dict(request.context or {})
    requested_use_eve = gateway_context.pop("use_eve", True)
    gateway_context.setdefault("_endpoint", "model.legacy.query")
    result = await eve_agent.handle(
        query=request.prompt,
        user_id=request.user_id,
        context=gateway_context,
    )
    result.setdefault("eve", {})
    result["eve"]["orchestrator"] = "eve"
    result["eve"]["orchestration_enforced"] = True
    if requested_use_eve is False:
        result["eve"]["legacy_use_eve_override_ignored"] = True
    return FoundationModelQueryResponse(**result)


@app.get("/api/v1/model/eve/health")
async def eve_model_health():
    """Preferred health path for EVE-orchestrated model access."""
    gateway = await foundation_gateway.health()
    return {
        "orchestrator": "eve",
        "orchestration_enforced": True,
        "model_gateway": gateway,
    }


@app.post("/api/v1/model/eve/query", response_model=FoundationModelQueryResponse)
async def eve_model_query(request: FoundationModelQueryRequest):
    """Preferred model query path; always orchestrated by EVE."""
    gateway_context: Dict[str, Any] = dict(request.context or {})
    gateway_context.setdefault("_endpoint", "eve.model.query")
    result = await eve_agent.handle(
        query=request.prompt,
        user_id=request.user_id,
        context=gateway_context,
    )
    result.setdefault("eve", {})
    result["eve"]["orchestrator"] = "eve"
    result["eve"]["orchestration_enforced"] = True
    return FoundationModelQueryResponse(**result)


@app.get("/api/v1/model/foundation/health")
async def foundation_model_health():
    """Foundation-model alias of EVE health endpoint."""
    return await eve_model_health()


@app.post("/api/v1/model/foundation/query", response_model=FoundationModelQueryResponse)
async def foundation_model_query(request: FoundationModelQueryRequest):
    """Foundation-model alias of EVE model query endpoint."""
    return await eve_model_query(request)


@app.post("/api/v1/model/jarvis/feedback")
async def legacy_model_feedback(request: FoundationModelFeedbackRequest):
    """
    Capture post-response feedback for continual learning pipelines.
    """
    queue_result = await foundation_gateway.enqueue_feedback(
        interaction_id=request.interaction_id,
        user_id=request.user_id,
        rating=request.rating,
        correction=request.correction,
        metadata=request.metadata,
    )

    pipeline = get_secure_data_pipeline()
    storage_result = pipeline.ingest_model_feedback(
        interaction_id=request.interaction_id,
        user_id=request.user_id or "anonymous",
        rating=request.rating,
        correction=request.correction,
        metadata=request.metadata,
    )

    return {
        "queued_for_training": queue_result.get("queued", False),
        "queue_path": queue_result.get("queue_path"),
        "feedback_id": storage_result.get("feedback_id"),
        "stored_at": storage_result.get("stored_at"),
    }


@app.post("/api/v1/model/foundation/feedback")
async def foundation_model_feedback(request: FoundationModelFeedbackRequest):
    """Foundation-model alias of legacy feedback endpoint."""
    return await legacy_model_feedback(request)


# MARK: - Analytics Endpoints (for data collection)

@app.post("/api/v1/analytics/event")
async def log_analytics_event(
    event_type: str,
    event_data: dict,
    background_tasks: BackgroundTasks
):
    """Log analytics event for data collection."""
    # In production: store in analytics database
    background_tasks.add_task(store_analytics_event, event_type, event_data)
    return {"status": "logged"}


async def store_analytics_event(event_type: str, event_data: dict):
    """Background task to store analytics."""
    logger.info(f"Analytics event: {event_type}")


# MARK: - Helper Functions

def extract_drug_name(query: str) -> Optional[str]:
    """Extract drug name from a query string."""
    # Simple extraction - in production use NER
    words = query.split()
    # Common drug name patterns
    for i, word in enumerate(words):
        if word in ["of", "about", "for"] and i + 1 < len(words):
            return words[i + 1].rstrip("?.,!")
    return None


# MARK: - Error Handlers

@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail,
            "status_code": exc.status_code,
        },
    )


@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    logger.error(f"Unhandled exception: {exc}")
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "status_code": 500,
        },
    )


# MARK: - Main

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
