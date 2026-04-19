from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi import HTTPException

from api.schemas.medication_scan import (
    ImportToProfileRequest,
    ImportToProfileResponse,
    InteractionCheckRequest,
    InteractionCheckResult,
    ParseOCRRequest,
    ParseOCRResponse,
    ReminderCreateRequest,
    ReminderCreateResponse,
    ScanDocumentRequest,
    ScanDocumentResponse,
)
from services.barcode_resolver import MedicationBarcodeResolverService
from services.document_parser import MedicationDocumentParser
from services.interaction_service import MedicationInteractionService
from services.knowledge_base_service import KnowledgeBaseService
from services.medication_importer import MedicationImportService
from services.medication_normalizer import MedicationNormalizationService


router = APIRouter(prefix="/api/v1/medications", tags=["medication-scan"])

_kb_service = KnowledgeBaseService()
_normalizer = MedicationNormalizationService(_kb_service)
_document_parser = MedicationDocumentParser(
    knowledge_base_service=_kb_service,
    normalizer=_normalizer,
)
_barcode_resolver = MedicationBarcodeResolverService(_normalizer)
_import_service = MedicationImportService()
_interaction_service = MedicationInteractionService(_kb_service)


@router.post("/resolve-barcodes")
async def resolve_scan_barcodes(payload: dict[str, Any]) -> dict[str, Any]:
    codes = payload.get("codes", [])
    if not isinstance(codes, list):
        raise HTTPException(status_code=400, detail="codes must be a list")
    normalized_codes = [code for code in codes if isinstance(code, dict)]
    return _barcode_resolver.resolve_many(normalized_codes)


@router.post("/scan-document", response_model=ScanDocumentResponse)
async def scan_document(request: ScanDocumentRequest) -> ScanDocumentResponse:
    bundle = _document_parser.parse_document(
        pages=[page.model_dump() for page in request.pages],
        qr_codes=[qr.model_dump() for qr in request.qr_codes],
        current_medications=[med.model_dump() for med in request.current_medications],
        user_id=request.user_id,
        source_text_raw=request.source_text_raw,
        follow_qr_links=request.follow_qr_links,
    )

    persisted = _import_service.persist_document(
        document_id=bundle.document["source_document_id"],
        user_id=request.user_id,
        pages=[page.model_dump() for page in request.pages],
        source_text_raw=bundle.document["source_text_raw"],
        qr_codes=bundle.qr_codes_found,
        extraction_warnings=bundle.extraction_warnings,
        store_source_images=request.store_source_images,
    )
    bundle.document["page_image_paths"] = persisted["page_image_paths"]

    duplicate_ids = {item["candidate_id"] for item in bundle.duplicate_candidates}
    for candidate in bundle.candidates:
        if candidate["candidate_id"] in duplicate_ids:
            candidate["duplicate_therapy_signal"] = True

    return ScanDocumentResponse(
        document=bundle.document,
        candidate_medications=bundle.candidates,
        suggested_prompts=bundle.suggested_prompts,
        duplicate_candidates=bundle.duplicate_candidates,
    )


@router.post("/parse-ocr", response_model=ParseOCRResponse)
async def parse_ocr(request: ParseOCRRequest) -> ParseOCRResponse:
    bundle = _document_parser.parse_document(
        pages=[page.model_dump() for page in request.pages],
        qr_codes=[qr.model_dump() for qr in request.qr_codes],
        current_medications=[],
        source_document_id=request.source_document_id,
        user_id=request.user_id,
        source_text_raw=request.source_text_raw,
        follow_qr_links=request.follow_qr_links,
    )

    return ParseOCRResponse(
        source_document_id=bundle.document["source_document_id"],
        candidate_medications=bundle.candidates,
        qr_codes_found=bundle.qr_codes_found,
        extraction_warnings=bundle.extraction_warnings,
    )


@router.post("/check-interactions", response_model=InteractionCheckResult)
async def check_scan_interactions(request: InteractionCheckRequest) -> InteractionCheckResult:
    result = await _interaction_service.review_candidate(
        candidate=request.candidate.model_dump(),
        current_medications=[med.model_dump() for med in request.current_medications],
    )
    return InteractionCheckResult(**result)


@router.post("/create-reminder", response_model=ReminderCreateResponse)
async def create_scan_reminder(request: ReminderCreateRequest) -> ReminderCreateResponse:
    candidate = request.candidate
    suggested_time = request.reminder_time
    repeat_interval = request.repeat_interval or "Daily"

    if not suggested_time:
        timing = (candidate.timing_instructions or "").lower()
        if "bedtime" in timing or "nightly" in timing:
            suggested_time = "21:00"
        elif "morning" in timing:
            suggested_time = "08:00"
        elif "lunch" in timing or "noon" in timing:
            suggested_time = "12:00"
        else:
            suggested_time = "08:00"

    return ReminderCreateResponse(
        candidate_id=candidate.candidate_id,
        suggested_time=suggested_time,
        repeat_interval=repeat_interval,
        prompt="Reminder details prepared. Confirm the time on device before scheduling notifications.",
    )


@router.post("/import-to-profile", response_model=ImportToProfileResponse)
async def import_scan_to_profile(request: ImportToProfileRequest) -> ImportToProfileResponse:
    candidate = request.candidate.model_dump()
    duplicate = _import_service.detect_duplicate(candidate, [med.model_dump() for med in request.current_medications])
    imported = bool(request.accepted)
    if duplicate and imported and not request.confirm_duplicate_update:
        imported = False
    try:
        imported_payload = _import_service.build_import_payload(candidate) if imported else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit_id = _import_service.write_import_audit(
        user_id=request.user_id,
        candidate=candidate,
        imported=imported,
        duplicate_summary=duplicate["summary"] if duplicate else None,
        reminder_requested=request.reminder_requested,
        interaction_check_requested=request.interaction_check_requested,
    )

    return ImportToProfileResponse(
        imported=imported,
        imported_medication=imported_payload,
        duplicate_detected=duplicate is not None,
        duplicate_summary=duplicate["summary"] if duplicate else None,
        audit_id=audit_id,
        extraction_warnings=candidate.get("extraction_warnings", []),
    )
