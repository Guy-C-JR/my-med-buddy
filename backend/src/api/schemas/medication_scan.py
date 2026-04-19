from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class DocumentPagePayload(BaseModel):
    page_index: int = 0
    image_base64: str | None = None
    ocr_text: str | None = None
    width: int | None = None
    height: int | None = None


class QRCodePayload(BaseModel):
    page_index: int = 0
    payload: str
    symbology: str | None = None
    bounding_box: list[float] | None = None


class MedicationProfileEntry(BaseModel):
    id: str | None = None
    name: str
    generic_name: str | None = None
    brand_names: list[str] = Field(default_factory=list)
    drug_class: str | None = None
    dosage: str | None = None
    dosage_unit: str | None = None
    route: str | None = None
    frequency: str | None = None
    is_active: bool = True


class ResolvedQRCode(BaseModel):
    page_index: int = 0
    payload: str
    symbology: str | None = None
    kind: str
    fetch_status: str
    resolved_url: str | None = None
    final_url: str | None = None
    domain: str | None = None
    title: str | None = None
    content_type: str | None = None
    snippet: str | None = None
    trusted: bool = False
    warnings: list[str] = Field(default_factory=list)


class MedicationExtractionCandidate(BaseModel):
    candidate_id: str
    drug_name_raw: str | None = None
    drug_name_normalized: str | None = None
    brand_name: str | None = None
    generic_name: str | None = None
    normalization_source: str | None = None
    normalization_identifier: str | None = None
    normalization_match_type: str | None = None
    normalization_hook: str | None = None
    strength_value: str | None = None
    strength_unit: str | None = None
    dosage_form: str | None = None
    route_of_administration: str | None = None
    sig_raw: str | None = None
    frequency: str | None = None
    timing_instructions: str | None = None
    dose_amount: str | None = None
    dose_unit: str | None = None
    quantity: str | None = None
    days_supply: str | None = None
    refill_count: str | None = None
    rx_number: str | None = None
    ndc: str | None = None
    prescriber_name: str | None = None
    pharmacy_name: str | None = None
    fill_date: str | None = None
    expiration_date: str | None = None
    indication: str | None = None
    warnings_cautions: list[str] = Field(default_factory=list)
    scan_confidence: float
    extraction_warnings: list[str] = Field(default_factory=list)
    source_document_id: str
    source_qr_urls: list[str] = Field(default_factory=list)
    source_text_raw: str
    manufacturer: str | None = None
    lot_number: str | None = None
    pharmacy_phone: str | None = None
    pharmacy_address: str | None = None
    substitution_allowed: str | None = None
    patient_name: str | None = None
    patient_dob: str | None = None
    insurance_bin: str | None = None
    insurance_pcn: str | None = None
    insurance_group: str | None = None
    medication_class: str | None = None
    prn: bool | None = None
    max_daily_dose: str | None = None
    taper_schedule: str | None = None
    duplicate_therapy_signal: bool = False
    controlled_substance_flag: bool = False
    special_storage_instructions: str | None = None
    food_instructions: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)


class SuggestedPrompt(BaseModel):
    kind: Literal["add_to_chart", "setup_reminder", "check_interactions", "review_concerns"]
    prompt: str
    yes_label: str = "Yes"
    no_label: str = "No"
    candidate_id: str | None = None


class ScannedDocumentRecord(BaseModel):
    source_document_id: str
    user_id: str | None = None
    created_at: datetime
    page_count: int
    source: str = "scanned_document"
    source_text_raw: str
    page_image_paths: list[str] = Field(default_factory=list)
    qr_codes_found: list[ResolvedQRCode] = Field(default_factory=list)
    document_type: str
    scan_confidence: float
    extraction_warnings: list[str] = Field(default_factory=list)


class ScanDocumentRequest(BaseModel):
    user_id: str | None = None
    pages: list[DocumentPagePayload]
    qr_codes: list[QRCodePayload] = Field(default_factory=list)
    source_text_raw: str | None = None
    current_medications: list[MedicationProfileEntry] = Field(default_factory=list)
    follow_qr_links: bool = True
    store_source_images: bool = True


class ScanDocumentResponse(BaseModel):
    document: ScannedDocumentRecord
    candidate_medications: list[MedicationExtractionCandidate] = Field(default_factory=list)
    suggested_prompts: list[SuggestedPrompt] = Field(default_factory=list)
    duplicate_candidates: list[dict[str, Any]] = Field(default_factory=list)


class ParseOCRRequest(BaseModel):
    user_id: str | None = None
    pages: list[DocumentPagePayload]
    qr_codes: list[QRCodePayload] = Field(default_factory=list)
    source_document_id: str | None = None
    source_text_raw: str | None = None
    follow_qr_links: bool = True


class ParseOCRResponse(BaseModel):
    source_document_id: str
    candidate_medications: list[MedicationExtractionCandidate] = Field(default_factory=list)
    qr_codes_found: list[ResolvedQRCode] = Field(default_factory=list)
    extraction_warnings: list[str] = Field(default_factory=list)


class InteractionCheckRequest(BaseModel):
    user_id: str | None = None
    candidate: MedicationExtractionCandidate
    current_medications: list[MedicationProfileEntry] = Field(default_factory=list)


class InteractionConcern(BaseModel):
    kind: str
    severity: str
    summary: str
    details: str | None = None
    related_medication: str | None = None


class InteractionCheckResult(BaseModel):
    candidate_id: str
    interactions: list[dict[str, Any]] = Field(default_factory=list)
    concerns: list[InteractionConcern] = Field(default_factory=list)
    summary: str


class ReminderCreateRequest(BaseModel):
    user_id: str | None = None
    candidate: MedicationExtractionCandidate
    reminder_time: str | None = None
    repeat_interval: str | None = None


class ReminderCreateResponse(BaseModel):
    candidate_id: str
    suggested_time: str | None = None
    repeat_interval: str
    prompt: str


class ImportToProfileRequest(BaseModel):
    user_id: str | None = None
    candidate: MedicationExtractionCandidate
    current_medications: list[MedicationProfileEntry] = Field(default_factory=list)
    accepted: bool = True
    confirm_duplicate_update: bool = False
    reminder_requested: bool = False
    interaction_check_requested: bool = False


class ImportToProfileResponse(BaseModel):
    imported: bool
    imported_medication: dict[str, Any] | None = None
    duplicate_detected: bool = False
    duplicate_summary: str | None = None
    audit_id: str
    extraction_warnings: list[str] = Field(default_factory=list)
