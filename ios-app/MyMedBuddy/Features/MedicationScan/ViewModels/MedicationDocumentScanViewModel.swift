import Foundation
import ImageIO
import PhotosUI
import SwiftUI

@MainActor
final class MedicationDocumentScanViewModel: ObservableObject {
    enum Phase: Equatable {
        case entry
        case processing
        case review
        case reminderPrompt
        case reminderSchedule
        case safetyPrompt
        case results
    }

    @Published var phase: Phase = .entry
    @Published var progressStep: MedicationDocumentProcessingStep?
    @Published var completedSteps: [MedicationDocumentProcessingStep] = []
    @Published var capturedPages: [UIImage] = []
    @Published var response: MedicationDocumentScanResponseContract?
    @Published var currentCandidateIndex: Int = 0
    @Published var reminderRequested = false
    @Published var interactionCheckRequested = true
    @Published var suggestedReminderTime: Date = Date()
    @Published var suggestedRepeatInterval: String = "Daily"
    @Published var addedMedications: [Medication] = []
    @Published var reminderMessages: [String] = []
    @Published var interactionSummaries: [MedicationInteractionReviewContract] = []
    @Published var declinedCandidates: [MedicationExtractionCandidateContract] = []
    @Published var errorMessage = ""
    @Published var showError = false

    private let scanService: MedicationDocumentScanService
    private let apiService: APIService
    private let pipelineUserIDKey = "medicationDocumentScanPipelineUserID"

    init(
        scanService: MedicationDocumentScanService = MedicationDocumentScanService(),
        apiService: APIService = .shared
    ) {
        self.scanService = scanService
        self.apiService = apiService
    }

    var currentCandidate: MedicationExtractionCandidateContract? {
        guard let response, response.candidateMedications.indices.contains(currentCandidateIndex) else { return nil }
        return response.candidateMedications[currentCandidateIndex]
    }

    var currentDuplicateSummary: String? {
        guard let currentCandidate else { return nil }
        return response?.duplicateCandidates.first(where: { $0.candidateID == currentCandidate.candidateID })?.summary
    }

    var hasNextCandidate: Bool {
        guard let response else { return false }
        return currentCandidateIndex + 1 < response.candidateMedications.count
    }

    func importPhotos(_ items: [PhotosPickerItem], currentMedications: [Medication]) {
        Task {
            do {
                let images = try await loadImages(from: items)
                guard !images.isEmpty else {
                    showError(message: "Those photos could not be loaded for scanning.")
                    return
                }
                beginScan(with: images, currentMedications: currentMedications)
            } catch {
                showError(message: error.localizedDescription)
            }
        }
    }

    func importFiles(_ urls: [URL], currentMedications: [Medication]) {
        Task {
            do {
                let images = try loadImages(from: urls)
                guard !images.isEmpty else {
                    showError(message: "Those files could not be loaded for scanning.")
                    return
                }
                beginScan(with: images, currentMedications: currentMedications)
            } catch {
                showError(message: error.localizedDescription)
            }
        }
    }

    func beginScan(with pages: [UIImage], currentMedications: [Medication]) {
        capturedPages = pages
        phase = .processing
        completedSteps = []
        progressStep = nil
        errorMessage = ""

        Task {
            do {
                let currentProfile = currentMedications.map(Self.profileMedication(from:))
                let (preparedPages, qrCodes, sourceText) = try await scanService.preparePages(pages) { step in
                    await MainActor.run {
                        self.progressStep = step
                        if !self.completedSteps.contains(step) {
                            self.completedSteps.append(step)
                        }
                    }
                }

                let parsed = try await scanService.sendForParsing(
                    userID: pipelineUserID(),
                    pages: preparedPages,
                    qrCodes: qrCodes,
                    currentMedications: currentProfile,
                    sourceText: sourceText
                ) { step in
                    await MainActor.run {
                        self.progressStep = step
                        if !self.completedSteps.contains(step) {
                            self.completedSteps.append(step)
                        }
                    }
                }

                response = parsed
                currentCandidateIndex = 0
                phase = parsed.candidateMedications.isEmpty ? .results : .review
            } catch {
                showError(message: error.localizedDescription)
            }
        }
    }

    func acceptCurrentCandidate() {
        reminderRequested = false
        interactionCheckRequested = true
        phase = .reminderPrompt
    }

    func declineCurrentCandidate() {
        if let currentCandidate {
            declinedCandidates.append(currentCandidate)
        }
        advanceAfterCandidate()
    }

    func chooseReminder(_ shouldCreate: Bool) {
        reminderRequested = shouldCreate
        guard shouldCreate, let candidate = currentCandidate else {
            phase = .safetyPrompt
            return
        }

        Task {
            do {
                let suggestion = try await apiService.scanImportReminderSuggestion(
                    userID: pipelineUserID(),
                    candidate: candidate,
                    reminderTime: nil,
                    repeatInterval: nil
                )
                suggestedReminderTime = Self.date(fromClockString: suggestion.suggestedTime) ?? suggestedReminderTime
                suggestedRepeatInterval = suggestion.repeatInterval
                phase = .reminderSchedule
            } catch {
                showError(message: error.localizedDescription)
            }
        }
    }

    func continueAfterReminderSelection() {
        phase = .safetyPrompt
    }

    func chooseSafetyReview(_ shouldReview: Bool, medicationStore: MedicationStore, notificationManager: NotificationManager) {
        interactionCheckRequested = shouldReview
        finalizeCurrentCandidate(medicationStore: medicationStore, notificationManager: notificationManager)
    }

    private func finalizeCurrentCandidate(medicationStore: MedicationStore, notificationManager: NotificationManager) {
        guard let currentCandidate else {
            advanceAfterCandidate()
            return
        }

        Task {
            do {
                let currentProfile = medicationStore.medications.map(Self.profileMedication(from:))
                let importResponse = try await apiService.importMedicationFromScan(
                    userID: pipelineUserID(),
                    candidate: currentCandidate,
                    currentMedications: currentProfile,
                    confirmDuplicateUpdate: currentDuplicateSummary != nil,
                    reminderRequested: reminderRequested,
                    interactionCheckRequested: interactionCheckRequested
                )

                guard importResponse.imported, importResponse.importedMedication != nil else {
                    showError(message: importResponse.duplicateSummary ?? "This medication could not be imported safely from the scan.")
                    return
                }

                let medication = buildMedication(candidate: currentCandidate, importResponse: importResponse)
                let outcome = medicationStore.addOrActivateMedicationFromScan(medication)
                if outcome == .addedNew {
                    addedMedications.append(medication)
                } else {
                    addedMedications.append(medication)
                }

                if reminderRequested {
                    let reminder = Self.makeReminder(
                        for: medication,
                        time: suggestedReminderTime,
                        repeatIntervalLabel: suggestedRepeatInterval
                    )
                    medicationStore.addReminder(reminder)
                    let identifier = await notificationManager.scheduleMedicationReminder(
                        for: reminder,
                        medicationName: medication.name
                    )
                    medicationStore.updateReminderNotificationID(reminderID: reminder.id, notificationID: identifier)
                    reminderMessages.append("Reminder prepared for \(medication.name).")
                }

                if interactionCheckRequested {
                    let review = try await apiService.reviewImportedMedicationInteractions(
                        userID: pipelineUserID(),
                        candidate: currentCandidate,
                        currentMedications: currentProfile
                    )
                    interactionSummaries.append(review)
                }

                advanceAfterCandidate()
            } catch {
                showError(message: error.localizedDescription)
            }
        }
    }

    private func advanceAfterCandidate() {
        if hasNextCandidate {
            currentCandidateIndex += 1
            phase = .review
        } else {
            phase = .results
        }
    }

    func restart() {
        phase = .entry
        progressStep = nil
        completedSteps = []
        capturedPages = []
        response = nil
        currentCandidateIndex = 0
        reminderRequested = false
        interactionCheckRequested = true
        addedMedications = []
        reminderMessages = []
        interactionSummaries = []
        declinedCandidates = []
        errorMessage = ""
        showError = false
    }

    private func buildMedication(
        candidate: MedicationExtractionCandidateContract,
        importResponse: MedicationImportResponseContract
    ) -> Medication {
        let payload = importResponse.importedMedication
        var medication = Medication(
            name: payload?.name ?? candidate.primaryDisplayName,
            genericName: payload?.genericName ?? candidate.genericName ?? "",
            brandNames: payload?.brandNames ?? (candidate.brandName.map { [$0] } ?? []),
            drugClass: payload?.drugClass ?? candidate.medicationClass ?? "",
            dosage: payload?.dosage ?? candidate.strengthValue ?? candidate.doseAmount ?? "1",
            dosageUnit: Self.dosageUnit(from: payload?.dosageUnit ?? candidate.strengthUnit ?? candidate.doseUnit),
            frequency: Self.frequency(from: payload?.frequency ?? candidate.frequency),
            route: Self.route(from: payload?.route ?? candidate.routeOfAdministration),
            scheduledTimes: [suggestedReminderTime],
            indication: payload?.indication ?? candidate.indication,
            isActive: true,
            source: .scannedDocument,
            sourceDocumentID: payload?.sourceDocumentID ?? candidate.sourceDocumentID,
            scanConfidence: payload?.scanConfidence ?? candidate.scanConfidence,
            extractionWarnings: payload?.extractionWarnings ?? candidate.extractionWarnings,
            sourceTextRaw: payload?.sourceTextRaw ?? candidate.sourceTextRaw,
            sourceQRURLs: payload?.sourceQRURLs ?? candidate.sourceQRURLs,
            importAuditID: importResponse.auditID,
            normalizationSource: payload?.normalizationSource ?? candidate.normalizationSource,
            normalizationIdentifier: payload?.normalizationIdentifier ?? candidate.normalizationIdentifier,
            normalizationMatchType: payload?.normalizationMatchType ?? candidate.normalizationMatchType
        )
        medication.prescribedBy = payload?.prescribedBy ?? candidate.prescriberName
        medication.pharmacy = payload?.pharmacy ?? candidate.pharmacyName
        medication.refillsRemaining = Int(candidate.refillCount ?? "")
        medication.expirationDate = Self.date(fromBackendString: candidate.expirationDate)
        return medication
    }

    private func pipelineUserID() -> String {
        if let existing = UserDefaults.standard.string(forKey: pipelineUserIDKey), !existing.isEmpty {
            return existing
        }
        let generated = "scan-doc-\(UUID().uuidString.lowercased())"
        UserDefaults.standard.set(generated, forKey: pipelineUserIDKey)
        return generated
    }

    private func showError(message: String) {
        errorMessage = message
        showError = true
        phase = .entry
    }

    private func loadImages(from items: [PhotosPickerItem]) async throws -> [UIImage] {
        var images: [UIImage] = []
        for item in items {
            guard let data = try await item.loadTransferable(type: Data.self) else { continue }
            if let image = decodeImage(from: data) {
                images.append(image)
            }
        }
        return images
    }

    private func loadImages(from urls: [URL]) throws -> [UIImage] {
        var images: [UIImage] = []
        for url in urls {
            let needsSecurityScope = url.startAccessingSecurityScopedResource()
            defer {
                if needsSecurityScope {
                    url.stopAccessingSecurityScopedResource()
                }
            }

            let data = try Data(contentsOf: url)
            if let image = decodeImage(from: data) {
                images.append(image)
            }
        }
        return images
    }

    private func decodeImage(from data: Data) -> UIImage? {
        if let image = UIImage(data: data) {
            return image
        }
        guard
            let source = CGImageSourceCreateWithData(data as CFData, nil),
            let cgImage = CGImageSourceCreateImageAtIndex(source, 0, nil)
        else {
            return nil
        }
        let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any]
        let orientationValue = properties?[kCGImagePropertyOrientation] as? UInt32
        let orientation = Self.imageOrientation(from: orientationValue)
        return UIImage(cgImage: cgImage, scale: 1, orientation: orientation)
    }

    private static func imageOrientation(from exifOrientation: UInt32?) -> UIImage.Orientation {
        guard let exifOrientation else { return .up }
        switch exifOrientation {
        case 1: return .up
        case 2: return .upMirrored
        case 3: return .down
        case 4: return .downMirrored
        case 5: return .leftMirrored
        case 6: return .right
        case 7: return .rightMirrored
        case 8: return .left
        default: return .up
        }
    }

    private static func profileMedication(from medication: Medication) -> MedicationDocumentProfileMedication {
        MedicationDocumentProfileMedication(
            id: medication.id.uuidString,
            name: medication.name,
            genericName: medication.genericName.isEmpty ? nil : medication.genericName,
            brandNames: medication.brandNames,
            drugClass: medication.drugClass.isEmpty ? nil : medication.drugClass,
            dosage: medication.dosage,
            dosageUnit: medication.dosageUnit.rawValue,
            route: medication.route.rawValue,
            frequency: medication.frequency.rawValue,
            isActive: medication.isActive
        )
    }

    private static func dosageUnit(from raw: String?) -> DosageUnit {
        guard let raw else { return .tablets }
        return DosageUnit.allCases.first(where: { $0.rawValue.caseInsensitiveCompare(raw) == .orderedSame }) ?? .tablets
    }

    private static func route(from raw: String?) -> AdministrationRoute {
        guard let raw else { return .oral }
        switch raw.lowercased() {
        case "po", "oral":
            return .oral
        case "iv":
            return .intravenous
        case "im":
            return .injection
        case "sc", "sq":
            return .injection
        case "topical":
            return .topical
        case "inhaled":
            return .inhalation
        case "ophthalmic":
            return .ophthalmic
        case "otic":
            return .otic
        case "nasal":
            return .nasal
        case "transdermal":
            return .transdermal
        default:
            return AdministrationRoute.allCases.first(where: { $0.rawValue.caseInsensitiveCompare(raw) == .orderedSame }) ?? .oral
        }
    }

    private static func frequency(from raw: String?) -> MedicationFrequency {
        switch raw?.lowercased() {
        case "four_times_daily":
            return .fourTimesDaily
        case "three_times_daily":
            return .threeTimesDaily
        case "twice_daily":
            return .twiceDaily
        case "weekly":
            return .weekly
        case "as_needed":
            return .asNeeded
        default:
            return .daily
        }
    }

    private static func date(fromClockString raw: String?) -> Date? {
        guard let raw else { return nil }
        let formatter = DateFormatter()
        formatter.dateFormat = "HH:mm"
        formatter.locale = Locale(identifier: "en_US_POSIX")
        guard let base = formatter.date(from: raw) else { return nil }
        let calendar = Calendar.current
        let hour = calendar.component(.hour, from: base)
        let minute = calendar.component(.minute, from: base)
        return calendar.date(bySettingHour: hour, minute: minute, second: 0, of: Date())
    }

    private static func date(fromBackendString raw: String?) -> Date? {
        guard let raw, !raw.isEmpty else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "MM/dd/yyyy"
        return formatter.date(from: raw)
    }

    private static func makeReminder(
        for medication: Medication,
        time: Date,
        repeatIntervalLabel: String
    ) -> MedicationReminder {
        let interval: MedicationReminder.RepeatInterval
        switch repeatIntervalLabel.lowercased() {
        case "weekly":
            interval = .weekly
        default:
            interval = .daily
        }

        return MedicationReminder(
            id: UUID(),
            medicationId: medication.id,
            time: time,
            isEnabled: true,
            soundName: MedicationReminder.availableSounds.first ?? "Default",
            useVibration: true,
            repeatInterval: interval,
            notificationId: nil
        )
    }
}
