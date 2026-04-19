import Foundation
import UIKit

struct MedicationScanPageInput {
    let pageIndex: Int
    let image: UIImage
    let enhancedImage: UIImage
    let ocrText: String
    let width: Int
    let height: Int

    var imageBase64: String? {
        enhancedImage.jpegData(compressionQuality: 0.82)?.base64EncodedString()
    }
}

struct ExtractedQRCodePayload: Codable, Hashable, Identifiable {
    var id: String { "\(pageIndex)-\(payload)" }
    let pageIndex: Int
    let payload: String
    let symbology: String?
    let boundingBox: [CGFloat]?

    enum CodingKeys: String, CodingKey {
        case pageIndex = "page_index"
        case payload
        case symbology
        case boundingBox = "bounding_box"
    }
}

struct ResolvedMedicationBarcodeContract: Codable, Hashable, Identifiable {
    var id: String { "\(pageIndex)-\(payload)" }
    let pageIndex: Int
    let payload: String
    let symbology: String?
    let barcodeKind: String
    let ndcRaw: String?
    let matchedNDC: String?
    let drugNameNormalized: String?
    let genericName: String?
    let brandName: String?
    let normalizationSource: String?
    let normalizationIdentifier: String?
    let normalizationMatchType: String?
    let normalizationHook: String?
    let warnings: [String]
    let hintText: String?

    enum CodingKeys: String, CodingKey {
        case pageIndex = "page_index"
        case payload
        case symbology
        case barcodeKind = "barcode_kind"
        case ndcRaw = "ndc_raw"
        case matchedNDC = "matched_ndc"
        case drugNameNormalized = "drug_name_normalized"
        case genericName = "generic_name"
        case brandName = "brand_name"
        case normalizationSource = "normalization_source"
        case normalizationIdentifier = "normalization_identifier"
        case normalizationMatchType = "normalization_match_type"
        case normalizationHook = "normalization_hook"
        case warnings
        case hintText = "hint_text"
    }
}

struct MedicationBarcodeResolutionResponseContract: Codable, Hashable {
    let resolvedCodes: [ResolvedMedicationBarcodeContract]
    let matchedNDCs: [String]
    let barcodeHintText: String

    enum CodingKeys: String, CodingKey {
        case resolvedCodes = "resolved_codes"
        case matchedNDCs = "matched_ndcs"
        case barcodeHintText = "barcode_hint_text"
    }
}

struct MedicationDocumentRequestPage: Codable {
    let pageIndex: Int
    let imageBase64: String?
    let ocrText: String
    let width: Int
    let height: Int

    enum CodingKeys: String, CodingKey {
        case pageIndex = "page_index"
        case imageBase64 = "image_base64"
        case ocrText = "ocr_text"
        case width
        case height
    }
}

struct MedicationDocumentProfileMedication: Codable, Hashable {
    let id: String?
    let name: String
    let genericName: String?
    let brandNames: [String]
    let drugClass: String?
    let dosage: String?
    let dosageUnit: String?
    let route: String?
    let frequency: String?
    let isActive: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case genericName = "generic_name"
        case brandNames = "brand_names"
        case drugClass = "drug_class"
        case dosage
        case dosageUnit = "dosage_unit"
        case route
        case frequency
        case isActive = "is_active"
    }
}

struct ResolvedMedicationQRCode: Codable, Hashable, Identifiable {
    var id: String { "\(pageIndex)-\(payload)" }
    let pageIndex: Int
    let payload: String
    let symbology: String?
    let kind: String
    let fetchStatus: String
    let resolvedURL: String?
    let finalURL: String?
    let domain: String?
    let title: String?
    let contentType: String?
    let snippet: String?
    let trusted: Bool
    let warnings: [String]

    enum CodingKeys: String, CodingKey {
        case pageIndex = "page_index"
        case payload
        case symbology
        case kind
        case fetchStatus = "fetch_status"
        case resolvedURL = "resolved_url"
        case finalURL = "final_url"
        case domain
        case title
        case contentType = "content_type"
        case snippet
        case trusted
        case warnings
    }
}

struct MedicationExtractionCandidateContract: Codable, Hashable, Identifiable {
    let candidateID: String
    let drugNameRaw: String?
    let drugNameNormalized: String?
    let brandName: String?
    let genericName: String?
    let normalizationSource: String?
    let normalizationIdentifier: String?
    let normalizationMatchType: String?
    let normalizationHook: String?
    let strengthValue: String?
    let strengthUnit: String?
    let dosageForm: String?
    let routeOfAdministration: String?
    let sigRaw: String?
    let frequency: String?
    let timingInstructions: String?
    let doseAmount: String?
    let doseUnit: String?
    let quantity: String?
    let daysSupply: String?
    let refillCount: String?
    let rxNumber: String?
    let ndc: String?
    let prescriberName: String?
    let pharmacyName: String?
    let fillDate: String?
    let expirationDate: String?
    let indication: String?
    let warningsCautions: [String]
    let scanConfidence: Double
    let extractionWarnings: [String]
    let sourceDocumentID: String
    let sourceQRURLs: [String]
    let sourceTextRaw: String
    let manufacturer: String?
    let patientName: String?
    let patientDOB: String?
    let medicationClass: String?
    let prn: Bool?
    let taperSchedule: String?
    let duplicateTherapySignal: Bool
    let controlledSubstanceFlag: Bool
    let foodInstructions: String?
    let provenance: [String: String]?

    var id: String { candidateID }

    enum CodingKeys: String, CodingKey {
        case candidateID = "candidate_id"
        case drugNameRaw = "drug_name_raw"
        case drugNameNormalized = "drug_name_normalized"
        case brandName = "brand_name"
        case genericName = "generic_name"
        case normalizationSource = "normalization_source"
        case normalizationIdentifier = "normalization_identifier"
        case normalizationMatchType = "normalization_match_type"
        case normalizationHook = "normalization_hook"
        case strengthValue = "strength_value"
        case strengthUnit = "strength_unit"
        case dosageForm = "dosage_form"
        case routeOfAdministration = "route_of_administration"
        case sigRaw = "sig_raw"
        case frequency
        case timingInstructions = "timing_instructions"
        case doseAmount = "dose_amount"
        case doseUnit = "dose_unit"
        case quantity
        case daysSupply = "days_supply"
        case refillCount = "refill_count"
        case rxNumber = "rx_number"
        case ndc
        case prescriberName = "prescriber_name"
        case pharmacyName = "pharmacy_name"
        case fillDate = "fill_date"
        case expirationDate = "expiration_date"
        case indication
        case warningsCautions = "warnings_cautions"
        case scanConfidence = "scan_confidence"
        case extractionWarnings = "extraction_warnings"
        case sourceDocumentID = "source_document_id"
        case sourceQRURLs = "source_qr_urls"
        case sourceTextRaw = "source_text_raw"
        case manufacturer
        case patientName = "patient_name"
        case patientDOB = "patient_dob"
        case medicationClass = "medication_class"
        case prn
        case taperSchedule = "taper_schedule"
        case duplicateTherapySignal = "duplicate_therapy_signal"
        case controlledSubstanceFlag = "controlled_substance_flag"
        case foodInstructions = "food_instructions"
        case provenance
    }

    var primaryDisplayName: String {
        drugNameNormalized ?? drugNameRaw ?? genericName ?? "Medication"
    }

    var strengthSummary: String {
        [strengthValue, strengthUnit, dosageForm]
            .compactMap { value in
                guard let value, !value.isEmpty else { return nil }
                return value
            }
            .joined(separator: " ")
    }

    var confidenceLabel: String {
        switch scanConfidence {
        case 0.85...:
            return "High"
        case 0.65...:
            return "Medium"
        default:
            return "Needs Review"
        }
    }
}

struct MedicationDocumentRecordContract: Codable, Hashable {
    let sourceDocumentID: String
    let createdAt: Date
    let pageCount: Int
    let source: String
    let sourceTextRaw: String
    let pageImagePaths: [String]
    let qrCodesFound: [ResolvedMedicationQRCode]
    let documentType: String
    let scanConfidence: Double
    let extractionWarnings: [String]

    enum CodingKeys: String, CodingKey {
        case sourceDocumentID = "source_document_id"
        case createdAt = "created_at"
        case pageCount = "page_count"
        case source
        case sourceTextRaw = "source_text_raw"
        case pageImagePaths = "page_image_paths"
        case qrCodesFound = "qr_codes_found"
        case documentType = "document_type"
        case scanConfidence = "scan_confidence"
        case extractionWarnings = "extraction_warnings"
    }
}

struct MedicationSuggestedPromptContract: Codable, Hashable, Identifiable {
    let kind: String
    let prompt: String
    let yesLabel: String
    let noLabel: String
    let candidateID: String?

    var id: String { "\(kind)-\(candidateID ?? UUID().uuidString)" }

    enum CodingKeys: String, CodingKey {
        case kind
        case prompt
        case yesLabel = "yes_label"
        case noLabel = "no_label"
        case candidateID = "candidate_id"
    }
}

struct MedicationDocumentScanResponseContract: Codable, Hashable {
    let document: MedicationDocumentRecordContract
    let candidateMedications: [MedicationExtractionCandidateContract]
    let suggestedPrompts: [MedicationSuggestedPromptContract]
    let duplicateCandidates: [MedicationDuplicateCandidateContract]

    enum CodingKeys: String, CodingKey {
        case document
        case candidateMedications = "candidate_medications"
        case suggestedPrompts = "suggested_prompts"
        case duplicateCandidates = "duplicate_candidates"
    }
}

struct MedicationDuplicateCandidateContract: Codable, Hashable, Identifiable {
    let candidateID: String
    let existingMedicationName: String?
    let summary: String
    let routeMatches: Bool?

    var id: String { candidateID }

    enum CodingKeys: String, CodingKey {
        case candidateID = "candidate_id"
        case existingMedicationName = "existing_medication_name"
        case summary
        case routeMatches = "route_matches"
    }
}

struct MedicationImportResponseContract: Codable, Hashable {
    let imported: Bool
    let importedMedication: ImportedMedicationPayload?
    let duplicateDetected: Bool
    let duplicateSummary: String?
    let auditID: String
    let extractionWarnings: [String]

    enum CodingKeys: String, CodingKey {
        case imported
        case importedMedication = "imported_medication"
        case duplicateDetected = "duplicate_detected"
        case duplicateSummary = "duplicate_summary"
        case auditID = "audit_id"
        case extractionWarnings = "extraction_warnings"
    }
}

struct ImportedMedicationPayload: Codable, Hashable {
    let id: String
    let name: String?
    let genericName: String?
    let brandNames: [String]?
    let drugClass: String?
    let dosage: String?
    let dosageUnit: String?
    let frequency: String?
    let route: String?
    let indication: String?
    let prescribedBy: String?
    let pharmacy: String?
    let source: String?
    let sourceDocumentID: String?
    let scanConfidence: Double?
    let extractionWarnings: [String]?
    let sourceTextRaw: String?
    let sourceQRURLs: [String]?
    let importStatus: String?
    let importedAt: String?
    let importAuditRequired: Bool?
    let normalizationSource: String?
    let normalizationIdentifier: String?
    let normalizationMatchType: String?
    let normalizationHook: String?

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case genericName = "generic_name"
        case brandNames = "brand_names"
        case drugClass = "drug_class"
        case dosage
        case dosageUnit = "dosage_unit"
        case frequency
        case route
        case indication
        case prescribedBy = "prescribed_by"
        case pharmacy
        case source
        case sourceDocumentID = "source_document_id"
        case scanConfidence = "scan_confidence"
        case extractionWarnings = "extraction_warnings"
        case sourceTextRaw = "source_text_raw"
        case sourceQRURLs = "source_qr_urls"
        case importStatus = "import_status"
        case importedAt = "imported_at"
        case importAuditRequired = "import_audit_required"
        case normalizationSource = "normalization_source"
        case normalizationIdentifier = "normalization_identifier"
        case normalizationMatchType = "normalization_match_type"
        case normalizationHook = "normalization_hook"
    }
}

struct MedicationInteractionConcernContract: Codable, Hashable, Identifiable {
    let kind: String
    let severity: String
    let summary: String
    let details: String?
    let relatedMedication: String?

    var id: String { "\(kind)-\(summary)" }

    enum CodingKeys: String, CodingKey {
        case kind
        case severity
        case summary
        case details
        case relatedMedication = "related_medication"
    }
}

struct MedicationInteractionReviewContract: Codable, Hashable {
    let candidateID: String
    let interactions: [[String: String]]
    let concerns: [MedicationInteractionConcernContract]
    let summary: String

    enum CodingKeys: String, CodingKey {
        case candidateID = "candidate_id"
        case interactions
        case concerns
        case summary
    }
}

struct MedicationReminderSuggestionContract: Codable, Hashable {
    let candidateID: String
    let suggestedTime: String?
    let repeatInterval: String
    let prompt: String

    enum CodingKeys: String, CodingKey {
        case candidateID = "candidate_id"
        case suggestedTime = "suggested_time"
        case repeatInterval = "repeat_interval"
        case prompt
    }
}

enum MedicationDocumentProcessingStep: String, CaseIterable, Identifiable {
    case enhancing = "Enhancing document"
    case detectingCodes = "Detecting barcodes and QR codes"
    case readingText = "Reading text"
    case extractingMeds = "Extracting medications"
    case validating = "Validating against medication database"

    var id: String { rawValue }
}

struct MedicationDocumentWorkflowResult {
    let addedMedications: [Medication]
    let reminderMessages: [String]
    let interactionSummaries: [MedicationInteractionReviewContract]
    let declinedCandidates: [MedicationExtractionCandidateContract]
}
