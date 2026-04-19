import Foundation

extension APIService {
    func resolveMedicationBarcodes(
        codes: [ExtractedQRCodePayload]
    ) async throws -> MedicationBarcodeResolutionResponseContract {
        let body: [String: Any] = [
            "codes": try APIService.dictionaryArray(from: codes),
        ]
        return try await post(endpoint: "/api/v1/medications/resolve-barcodes", body: body)
    }

    func scanMedicationDocument(
        userID: String?,
        pages: [MedicationDocumentRequestPage],
        qrCodes: [ExtractedQRCodePayload],
        currentMedications: [MedicationDocumentProfileMedication],
        sourceTextRaw: String
    ) async throws -> MedicationDocumentScanResponseContract {
        var body: [String: Any] = [
            "user_id": userID as Any,
            "pages": try APIService.dictionaryArray(from: pages),
            "qr_codes": try APIService.dictionaryArray(from: qrCodes),
            "source_text_raw": sourceTextRaw,
            "current_medications": try APIService.dictionaryArray(from: currentMedications),
            "follow_qr_links": true,
            "store_source_images": true,
        ]
        if userID == nil {
            body.removeValue(forKey: "user_id")
        }
        return try await post(endpoint: "/api/v1/medications/scan-document", body: body)
    }

    func scanImportReminderSuggestion(
        userID: String?,
        candidate: MedicationExtractionCandidateContract,
        reminderTime: String?,
        repeatInterval: String?
    ) async throws -> MedicationReminderSuggestionContract {
        var body: [String: Any] = [
            "candidate": try APIService.dictionary(from: candidate),
        ]
        if let userID {
            body["user_id"] = userID
        }
        if let reminderTime {
            body["reminder_time"] = reminderTime
        }
        if let repeatInterval {
            body["repeat_interval"] = repeatInterval
        }
        return try await post(endpoint: "/api/v1/medications/create-reminder", body: body)
    }

    func reviewImportedMedicationInteractions(
        userID: String?,
        candidate: MedicationExtractionCandidateContract,
        currentMedications: [MedicationDocumentProfileMedication]
    ) async throws -> MedicationInteractionReviewContract {
        var body: [String: Any] = [
            "candidate": try APIService.dictionary(from: candidate),
            "current_medications": try APIService.dictionaryArray(from: currentMedications),
        ]
        if let userID {
            body["user_id"] = userID
        }
        return try await post(endpoint: "/api/v1/medications/check-interactions", body: body)
    }

    func importMedicationFromScan(
        userID: String?,
        candidate: MedicationExtractionCandidateContract,
        currentMedications: [MedicationDocumentProfileMedication],
        confirmDuplicateUpdate: Bool,
        reminderRequested: Bool,
        interactionCheckRequested: Bool
    ) async throws -> MedicationImportResponseContract {
        var body: [String: Any] = [
            "candidate": try APIService.dictionary(from: candidate),
            "current_medications": try APIService.dictionaryArray(from: currentMedications),
            "accepted": true,
            "confirm_duplicate_update": confirmDuplicateUpdate,
            "reminder_requested": reminderRequested,
            "interaction_check_requested": interactionCheckRequested,
        ]
        if let userID {
            body["user_id"] = userID
        }
        return try await post(endpoint: "/api/v1/medications/import-to-profile", body: body)
    }
}

private extension APIService {
    static func dictionary<T: Encodable>(from value: T) throws -> [String: Any] {
        let data = try JSONEncoder().encode(value)
        let object = try JSONSerialization.jsonObject(with: data)
        guard let dictionary = object as? [String: Any] else {
            throw APIError.encodingFailed
        }
        return dictionary
    }

    static func dictionaryArray<T: Encodable>(from values: [T]) throws -> [[String: Any]] {
        try values.map { try dictionary(from: $0) }
    }
}
