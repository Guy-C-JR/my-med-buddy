/*
 MedicationStore
 Centralized app state for medications, reminders, and intake logs.
*/

import Foundation

enum ScanMedicationImportOutcome {
    case addedNew
    case updatedExisting
}

@MainActor
final class MedicationStore: ObservableObject {
    @Published private(set) var medications: [Medication] = []
    @Published private(set) var reminders: [MedicationReminder] = []
    @Published private(set) var logEntries: [MedicationLogEntry] = []
    @Published private(set) var diagnosisCodes: [DiagnosisCodeEntry] = []
    @Published private(set) var ehrConnections: [EHRSyncConnection] = EHRProvider.allCases.map { EHRSyncConnection(provider: $0) }

    private let userDefaults: UserDefaults
    private let apiService: APIService
    private let ehrSyncService: EHRSyncService
    private let medicationsKey = "medicationStore.medications"
    private let remindersKey = "medicationStore.reminders"
    private let logEntriesKey = "medicationStore.logEntries"
    private let diagnosisCodesKey = "medicationStore.diagnosisCodes"
    private let ehrConnectionsKey = "medicationStore.ehrConnections"
    private let pipelineUserIDKey = "medicationStore.pipelineUserID"

    init(
        userDefaults: UserDefaults = .standard,
        apiService: APIService = .shared,
        ehrSyncService: EHRSyncService = EHRSyncService()
    ) {
        self.userDefaults = userDefaults
        self.apiService = apiService
        self.ehrSyncService = ehrSyncService
        loadState()
    }

    var activeMedications: [Medication] {
        medications.filter(\.isActive)
    }

    var dueTodayMedications: [Medication] {
        activeMedications.filter(\.isDueToday)
    }

    var recentLogEntries: [MedicationLogEntry] {
        logEntries.sorted { $0.createdAt > $1.createdAt }
    }

    var profileLastUpdated: Date {
        let latestMedicationUpdate = medications.map(\.updatedAt).max() ?? .distantPast
        let latestDiagnosisUpdate = diagnosisCodes.map(\.dateAdded).max() ?? .distantPast
        let latestLogUpdate = logEntries.map(\.createdAt).max() ?? .distantPast
        return max(latestMedicationUpdate, latestDiagnosisUpdate, latestLogUpdate)
    }

    func medication(with id: UUID) -> Medication? {
        medications.first { $0.id == id }
    }

    func connection(for provider: EHRProvider) -> EHRSyncConnection {
        ehrConnections.first(where: { $0.provider == provider }) ?? EHRSyncConnection(provider: provider)
    }

    func upcomingReminders(limit: Int) -> [MedicationReminder] {
        let now = Date()
        return reminders
            .filter(\.isEnabled)
            .sorted { nextOccurrence(for: $0, referenceDate: now) < nextOccurrence(for: $1, referenceDate: now) }
            .prefix(limit)
            .map { $0 }
    }

    func addMedication(_ medication: Medication) {
        medications.insert(medication, at: 0)
        saveState()
        emitAppDataEvent(eventType: "medication_added", payload: medicationPayload(medication))
    }

    @discardableResult
    func addOrActivateMedicationFromScan(_ medication: Medication) -> ScanMedicationImportOutcome {
        let incomingKey = normalizedMedicationKey(for: medication)

        if let existingIndex = medications.firstIndex(where: { normalizedMedicationKey(for: $0) == incomingKey }) {
            var existing = medications[existingIndex]
            existing.isActive = true
            if existing.genericName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                existing.genericName = medication.genericName
            }
            if existing.scheduledTimes.isEmpty, !medication.scheduledTimes.isEmpty {
                existing.scheduledTimes = medication.scheduledTimes
            }
            existing.route = medication.route
            existing.frequency = medication.frequency
            existing.source = medication.source ?? existing.source
            existing.sourceDocumentID = medication.sourceDocumentID ?? existing.sourceDocumentID
            existing.scanConfidence = medication.scanConfidence ?? existing.scanConfidence
            existing.extractionWarnings = medication.extractionWarnings ?? existing.extractionWarnings
            existing.sourceTextRaw = medication.sourceTextRaw ?? existing.sourceTextRaw
            existing.sourceQRURLs = medication.sourceQRURLs ?? existing.sourceQRURLs
            existing.importAuditID = medication.importAuditID ?? existing.importAuditID
            existing.normalizationSource = medication.normalizationSource ?? existing.normalizationSource
            existing.normalizationIdentifier = medication.normalizationIdentifier ?? existing.normalizationIdentifier
            existing.normalizationMatchType = medication.normalizationMatchType ?? existing.normalizationMatchType
            existing.updatedAt = Date()
            medications[existingIndex] = existing
            saveState()
            emitAppDataEvent(eventType: "medication_scan_updated", payload: medicationPayload(existing))
            return .updatedExisting
        }

        addMedication(medication)
        emitAppDataEvent(eventType: "medication_scan_added", payload: medicationPayload(medication))
        return .addedNew
    }

    func updateMedication(_ medication: Medication) {
        guard let index = medications.firstIndex(where: { $0.id == medication.id }) else { return }
        var updated = medication
        updated.updatedAt = Date()
        medications[index] = updated
        saveState()
        emitAppDataEvent(eventType: "medication_updated", payload: medicationPayload(updated))
    }

    func removeMedication(id: UUID) {
        let removedMedication = medication(with: id)
        medications.removeAll { $0.id == id }
        reminders.removeAll { $0.medicationId == id }

        saveState()
        var payload: [String: Any] = ["medication_id": id.uuidString.lowercased()]
        if let removedMedication {
            payload["name"] = removedMedication.name
        }
        emitAppDataEvent(eventType: "medication_removed", payload: payload)
    }

    func addReminder(_ reminder: MedicationReminder) {
        reminders.insert(reminder, at: 0)
        saveState()
        emitAppDataEvent(eventType: "reminder_added", payload: reminderPayload(reminder))
    }

    func updateReminder(_ reminder: MedicationReminder) {
        guard let index = reminders.firstIndex(where: { $0.id == reminder.id }) else { return }
        reminders[index] = reminder
        saveState()
        emitAppDataEvent(eventType: "reminder_updated", payload: reminderPayload(reminder))
    }

    func removeReminder(id: UUID) {
        reminders.removeAll { $0.id == id }
        saveState()
        emitAppDataEvent(
            eventType: "reminder_removed",
            payload: ["reminder_id": id.uuidString.lowercased()]
        )
    }

    func updateReminderNotificationID(reminderID: UUID, notificationID: String?) {
        guard let index = reminders.firstIndex(where: { $0.id == reminderID }) else { return }
        reminders[index].notificationId = notificationID
        saveState()
    }

    func logMedicationIntake(
        medicationId: UUID,
        scheduledTime: Date,
        status: MedicationLogEntry.Status,
        actualTime: Date? = nil,
        notes: String? = nil
    ) {
        guard let medication = medication(with: medicationId) else { return }
        let entry = MedicationLogEntry(
            medicationId: medicationId,
            medicationName: medication.name,
            dosage: medication.formattedDosage,
            scheduledTime: scheduledTime,
            actualTime: actualTime,
            status: status,
            notes: notes
        )
        logEntries.insert(entry, at: 0)
        saveState()
        emitAppDataEvent(eventType: "medication_log_submitted", payload: logEntryPayload(entry))
    }

    func clearLogEntry(id: UUID) {
        logEntries.removeAll { $0.id == id }
        saveState()
        emitAppDataEvent(
            eventType: "medication_log_deleted",
            payload: ["log_id": id.uuidString.lowercased()]
        )
    }

    func addDiagnosisCode(_ code: DiagnosisCodeEntry) {
        let normalized = code.code.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !normalized.isEmpty else { return }

        var eventCode: DiagnosisCodeEntry?
        if let existingIndex = diagnosisCodes.firstIndex(where: {
            $0.code.uppercased() == normalized && $0.codingSystem == code.codingSystem
        }) {
            diagnosisCodes[existingIndex].title = code.title
            diagnosisCodes[existingIndex].source = code.source
            diagnosisCodes[existingIndex].dateAdded = Date()
            eventCode = diagnosisCodes[existingIndex]
        } else {
            var newCode = code
            newCode.code = normalized
            newCode.dateAdded = Date()
            diagnosisCodes.insert(newCode, at: 0)
            eventCode = newCode
        }
        saveState()
        if let eventCode {
            emitAppDataEvent(eventType: "diagnosis_code_upserted", payload: diagnosisPayload(eventCode))
        }
    }

    func removeDiagnosisCode(id: UUID) {
        diagnosisCodes.removeAll { $0.id == id }
        saveState()
        emitAppDataEvent(
            eventType: "diagnosis_code_removed",
            payload: ["diagnosis_id": id.uuidString.lowercased()]
        )
    }

    func setEHRConnection(provider: EHRProvider, isConnected: Bool) {
        guard let index = ehrConnections.firstIndex(where: { $0.provider == provider }) else {
            ehrConnections.append(
                EHRSyncConnection(
                    provider: provider,
                    isConnected: isConnected,
                    lastSyncAt: nil,
                    patientID: nil,
                    patientDisplayName: nil,
                    authExpiresAt: nil
                )
            )
            saveState()
            return
        }
        ehrConnections[index].isConnected = isConnected
        if !isConnected {
            ehrConnections[index].lastSyncAt = nil
            ehrConnections[index].patientID = nil
            ehrConnections[index].patientDisplayName = nil
            ehrConnections[index].authExpiresAt = nil
        }
        saveState()
        if !isConnected {
            emitAppDataEvent(
                eventType: "ehr_disconnected",
                payload: ["provider": provider.rawValue.lowercased()]
            )
        }
    }

    @discardableResult
    func connectEHR(provider: EHRProvider) async throws -> EHRConnectionSession {
        let session = try await ehrSyncService.connect(provider: provider)
        guard session.authorized else {
            throw EHRSyncError.notAuthorized
        }

        if let index = ehrConnections.firstIndex(where: { $0.provider == provider }) {
            ehrConnections[index].isConnected = true
            ehrConnections[index].patientID = session.patientID
            ehrConnections[index].patientDisplayName = session.patientDisplayName
            ehrConnections[index].authExpiresAt = session.expiresAt
        } else {
            ehrConnections.append(
                EHRSyncConnection(
                    provider: provider,
                    isConnected: true,
                    lastSyncAt: nil,
                    patientID: session.patientID,
                    patientDisplayName: session.patientDisplayName,
                    authExpiresAt: session.expiresAt
                )
            )
        }
        saveState()
        var payload: [String: Any] = [
            "provider": provider.rawValue.lowercased(),
            "authorized": session.authorized
        ]
        if let patientID = session.patientID {
            payload["patient_id"] = patientID
        }
        if let patientDisplayName = session.patientDisplayName {
            payload["patient_display_name"] = patientDisplayName
        }
        emitAppDataEvent(eventType: "ehr_connected", payload: payload)
        return session
    }

    @discardableResult
    func syncDiagnosesFromEHR(provider: EHRProvider) async throws -> Int {
        guard connection(for: provider).isConnected else {
            throw EHRSyncError.notAuthorized
        }

        let importResult = try await ehrSyncService.importDiagnosisCodes(provider: provider)
        let inboundCodes = importResult.diagnoses

        var addedCount = 0
        for code in inboundCodes {
            let alreadyExists = diagnosisCodes.contains {
                $0.code.uppercased() == code.code.uppercased() &&
                $0.codingSystem == code.codingSystem
            }
            if !alreadyExists {
                diagnosisCodes.insert(code, at: 0)
                addedCount += 1
            }
        }

        if let index = ehrConnections.firstIndex(where: { $0.provider == provider }) {
            ehrConnections[index].lastSyncAt = Date()
            ehrConnections[index].patientID = importResult.session.patientID ?? ehrConnections[index].patientID
            ehrConnections[index].patientDisplayName = importResult.session.patientDisplayName ?? ehrConnections[index].patientDisplayName
            ehrConnections[index].authExpiresAt = importResult.session.expiresAt ?? ehrConnections[index].authExpiresAt
        }
        saveState()
        emitAppDataEvent(
            eventType: "ehr_diagnoses_synced",
            payload: [
                "provider": provider.rawValue.lowercased(),
                "imported_count": addedCount,
                "codes": inboundCodes.map(\.code)
            ]
        )

        return addedCount
    }

    func weeklyAdherenceScore(referenceDate: Date = Date()) -> WeeklyAdherenceScore {
        let calendar = Calendar.current
        let weekStart = calendar.date(byAdding: .day, value: -6, to: calendar.startOfDay(for: referenceDate)) ?? referenceDate
        let weekEnd = referenceDate

        var expectedDoses = 0
        var takenDoses = 0
        var loggedDoses = 0

        for offset in 0..<7 {
            guard let day = calendar.date(byAdding: .day, value: offset, to: weekStart) else { continue }
            expectedDoses += expectedDosesForDay(day)
        }

        let weekLogs = logEntries.filter {
            $0.scheduledTime >= weekStart && $0.scheduledTime <= weekEnd
        }
        loggedDoses = weekLogs.count
        takenDoses = weekLogs.filter { $0.status == .taken }.count

        let streakDays = currentStreakDays(referenceDate: referenceDate, windowDays: 7)
        let adherencePercent = expectedDoses > 0 ? Int((Double(takenDoses) / Double(expectedDoses) * 100).rounded()) : 0

        let quests = [
            AdherenceQuest(
                title: "Dose Logger",
                subtitle: "Log 14 doses this week",
                progress: loggedDoses,
                target: 14,
                rewardXP: 120
            ),
            AdherenceQuest(
                title: "Accuracy Streak",
                subtitle: "Reach 85% weekly adherence",
                progress: adherencePercent,
                target: 85,
                rewardXP: 180
            ),
            AdherenceQuest(
                title: "Consistency",
                subtitle: "Maintain a 3-day completion streak",
                progress: streakDays,
                target: 3,
                rewardXP: 150
            )
        ]

        let questXP = quests
            .filter(\.isCompleted)
            .reduce(0) { $0 + $1.rewardXP }
        let activityXP = (takenDoses * 10) + (loggedDoses * 2)
        let totalXP = questXP + activityXP

        return WeeklyAdherenceScore(
            weekStart: weekStart,
            weekEnd: weekEnd,
            expectedDoses: expectedDoses,
            loggedDoses: loggedDoses,
            takenDoses: takenDoses,
            streakDays: streakDays,
            totalXP: totalXP,
            quests: quests
        )
    }

    func checkMissedMedications() {
        let calendar = Calendar.current
        let now = Date()
        var hasChanges = false

        for medication in dueTodayMedications where !medication.scheduledTimes.isEmpty {
            for scheduledTemplate in medication.scheduledTimes {
                let timeComponents = calendar.dateComponents([.hour, .minute], from: scheduledTemplate)
                guard let scheduledToday = calendar.date(bySettingHour: timeComponents.hour ?? 0, minute: timeComponents.minute ?? 0, second: 0, of: now) else {
                    continue
                }

                guard scheduledToday < now.addingTimeInterval(-30 * 60) else {
                    continue
                }

                let alreadyLogged = logEntries.contains {
                    $0.medicationId == medication.id &&
                    calendar.isDate($0.scheduledTime, equalTo: scheduledToday, toGranularity: .minute)
                }

                if !alreadyLogged {
                    let missed = MedicationLogEntry(
                        medicationId: medication.id,
                        medicationName: medication.name,
                        dosage: medication.formattedDosage,
                        scheduledTime: scheduledToday,
                        actualTime: nil,
                        status: .missed,
                        notes: "Automatically marked as missed."
                    )
                    logEntries.insert(missed, at: 0)
                    hasChanges = true
                    emitAppDataEvent(eventType: "medication_log_submitted", payload: logEntryPayload(missed))
                }
            }
        }

        if hasChanges {
            saveState()
        }
    }

    func saveState() {
        persist(medications, key: medicationsKey)
        persist(reminders, key: remindersKey)
        persist(logEntries, key: logEntriesKey)
        persist(diagnosisCodes, key: diagnosisCodesKey)
        persist(ehrConnections, key: ehrConnectionsKey)
    }

    private func loadState() {
        medications = restore([Medication].self, key: medicationsKey) ?? []
        reminders = restore([MedicationReminder].self, key: remindersKey) ?? []
        logEntries = restore([MedicationLogEntry].self, key: logEntriesKey) ?? []
        diagnosisCodes = restore([DiagnosisCodeEntry].self, key: diagnosisCodesKey) ?? []

        let storedConnections = restore([EHRSyncConnection].self, key: ehrConnectionsKey) ?? []
        if storedConnections.isEmpty {
            ehrConnections = EHRProvider.allCases.map { EHRSyncConnection(provider: $0) }
        } else {
            // Ensure new providers are added if app enum grows in future.
            var merged = storedConnections
            for provider in EHRProvider.allCases where !merged.contains(where: { $0.provider == provider }) {
                merged.append(EHRSyncConnection(provider: provider))
            }
            ehrConnections = merged
        }
    }

    private func nextOccurrence(for reminder: MedicationReminder, referenceDate: Date) -> Date {
        let calendar = Calendar.current
        let timeComponents = calendar.dateComponents([.hour, .minute], from: reminder.time)
        guard let todayAtTime = calendar.date(bySettingHour: timeComponents.hour ?? 0, minute: timeComponents.minute ?? 0, second: 0, of: referenceDate) else {
            return referenceDate
        }

        if todayAtTime > referenceDate {
            return todayAtTime
        }
        return calendar.date(byAdding: .day, value: 1, to: todayAtTime) ?? todayAtTime
    }

    private func expectedDosesForDay(_ day: Date) -> Int {
        medications.reduce(0) { partial, medication in
            partial + expectedDoseCount(for: medication, on: day)
        }
    }

    private func expectedDoseCount(for medication: Medication, on day: Date) -> Int {
        guard medication.isActive else { return 0 }
        if day < Calendar.current.startOfDay(for: medication.startDate) { return 0 }
        if let endDate = medication.endDate, day > Calendar.current.startOfDay(for: endDate) { return 0 }
        if medication.asNeeded { return 0 }

        let dosesPerScheduledDay: Int = {
            if !medication.scheduledTimes.isEmpty {
                return medication.scheduledTimes.count
            }
            return max(medication.frequency.timesPerDay, 1)
        }()

        switch medication.frequency {
        case .daily, .twiceDaily, .threeTimesDaily, .fourTimesDaily:
            return dosesPerScheduledDay
        case .everyOtherDay:
            let dayDiff = Calendar.current.dateComponents([.day], from: Calendar.current.startOfDay(for: medication.startDate), to: day).day ?? 0
            return dayDiff % 2 == 0 ? dosesPerScheduledDay : 0
        case .weekly:
            let startWeekday = Calendar.current.component(.weekday, from: medication.startDate)
            let dayWeekday = Calendar.current.component(.weekday, from: day)
            return startWeekday == dayWeekday ? dosesPerScheduledDay : 0
        case .biweekly:
            let startWeekday = Calendar.current.component(.weekday, from: medication.startDate)
            let dayWeekday = Calendar.current.component(.weekday, from: day)
            guard startWeekday == dayWeekday else { return 0 }
            let weekDiff = Calendar.current.dateComponents([.weekOfYear], from: medication.startDate, to: day).weekOfYear ?? 0
            return weekDiff % 2 == 0 ? dosesPerScheduledDay : 0
        case .monthly:
            let startDay = Calendar.current.component(.day, from: medication.startDate)
            let dayOfMonth = Calendar.current.component(.day, from: day)
            return startDay == dayOfMonth ? dosesPerScheduledDay : 0
        case .custom:
            return dosesPerScheduledDay
        case .asNeeded:
            return 0
        }
    }

    private func currentStreakDays(referenceDate: Date, windowDays: Int) -> Int {
        let calendar = Calendar.current
        var streak = 0
        var inspectedDays = 0
        var currentDay = calendar.startOfDay(for: referenceDate)

        while inspectedDays < windowDays {
            let expected = expectedDosesForDay(currentDay)
            if expected > 0 {
                let taken = logEntries.filter {
                    $0.status == .taken &&
                    calendar.isDate($0.scheduledTime, inSameDayAs: currentDay)
                }.count

                if taken >= expected {
                    streak += 1
                } else {
                    break
                }
            }

            guard let previousDay = calendar.date(byAdding: .day, value: -1, to: currentDay) else { break }
            currentDay = previousDay
            inspectedDays += 1
        }

        return streak
    }

    private func emitAppDataEvent(eventType: String, payload: [String: Any]) {
        guard JSONSerialization.isValidJSONObject(payload) else { return }
        let userID = pipelineUserID()
        let apiService = self.apiService

        Task(priority: .utility) {
            _ = try? await apiService.ingestAppData(
                userID: userID,
                eventType: eventType,
                payload: payload
            )
        }
    }

    private func pipelineUserID() -> String {
        if let existing = userDefaults.string(forKey: pipelineUserIDKey), !existing.isEmpty {
            return existing
        }
        let generated = "ios-\(UUID().uuidString.lowercased())"
        userDefaults.set(generated, forKey: pipelineUserIDKey)
        return generated
    }

    private func medicationPayload(_ medication: Medication) -> [String: Any] {
        var payload: [String: Any] = [
            "medication_id": medication.id.uuidString.lowercased(),
            "name": medication.name,
            "generic_name": medication.genericName,
            "dosage": medication.dosage,
            "dosage_unit": medication.dosageUnit.rawValue,
            "frequency": medication.frequency.rawValue,
            "route": medication.route.rawValue,
            "is_active": medication.isActive,
            "as_needed": medication.asNeeded,
            "scheduled_times": medication.scheduledTimes.map(isoTimestamp),
            "start_date": isoTimestamp(medication.startDate),
            "updated_at": isoTimestamp(medication.updatedAt)
        ]
        if let endDate = medication.endDate {
            payload["end_date"] = isoTimestamp(endDate)
        }
        if let indication = medication.indication, !indication.isEmpty {
            payload["indication"] = indication
        }
        if let source = medication.source {
            payload["source"] = source.rawValue
        }
        if let sourceDocumentID = medication.sourceDocumentID, !sourceDocumentID.isEmpty {
            payload["source_document_id"] = sourceDocumentID
        }
        if let scanConfidence = medication.scanConfidence {
            payload["scan_confidence"] = scanConfidence
        }
        if let extractionWarnings = medication.extractionWarnings, !extractionWarnings.isEmpty {
            payload["extraction_warnings"] = extractionWarnings
        }
        if let sourceQRURLs = medication.sourceQRURLs, !sourceQRURLs.isEmpty {
            payload["source_qr_urls"] = sourceQRURLs
        }
        if let importAuditID = medication.importAuditID, !importAuditID.isEmpty {
            payload["import_audit_id"] = importAuditID
        }
        if let normalizationSource = medication.normalizationSource, !normalizationSource.isEmpty {
            payload["normalization_source"] = normalizationSource
        }
        if let normalizationIdentifier = medication.normalizationIdentifier, !normalizationIdentifier.isEmpty {
            payload["normalization_identifier"] = normalizationIdentifier
        }
        if let normalizationMatchType = medication.normalizationMatchType, !normalizationMatchType.isEmpty {
            payload["normalization_match_type"] = normalizationMatchType
        }
        return payload
    }

    private func reminderPayload(_ reminder: MedicationReminder) -> [String: Any] {
        [
            "reminder_id": reminder.id.uuidString.lowercased(),
            "medication_id": reminder.medicationId.uuidString.lowercased(),
            "time": isoTimestamp(reminder.time),
            "enabled": reminder.isEnabled,
            "repeat_interval": reminder.repeatInterval.rawValue,
            "sound_name": reminder.soundName
        ]
    }

    private func logEntryPayload(_ entry: MedicationLogEntry) -> [String: Any] {
        var payload: [String: Any] = [
            "log_id": entry.id.uuidString.lowercased(),
            "medication_id": entry.medicationId.uuidString.lowercased(),
            "medication_name": entry.medicationName,
            "status": entry.status.rawValue.lowercased(),
            "scheduled_time": isoTimestamp(entry.scheduledTime),
            "created_at": isoTimestamp(entry.createdAt)
        ]
        if let actualTime = entry.actualTime {
            payload["actual_time"] = isoTimestamp(actualTime)
        }
        if let notes = entry.notes, !notes.isEmpty {
            payload["notes"] = notes
        }
        return payload
    }

    private func diagnosisPayload(_ diagnosis: DiagnosisCodeEntry) -> [String: Any] {
        [
            "diagnosis_id": diagnosis.id.uuidString.lowercased(),
            "code": diagnosis.code.uppercased(),
            "title": diagnosis.title,
            "coding_system": diagnosis.codingSystem.rawValue,
            "source": diagnosis.source.rawValue,
            "date_added": isoTimestamp(diagnosis.dateAdded)
        ]
    }

    private func isoTimestamp(_ date: Date) -> String {
        Self.pipelineDateFormatter.string(from: date)
    }

    private func normalizedMedicationKey(for medication: Medication) -> String {
        let normalizedName = medication.name
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        let normalizedDose = medication.dosage
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
        let normalizedUnit = medication.dosageUnit.rawValue.lowercased()
        return "\(normalizedName)|\(normalizedDose)|\(normalizedUnit)"
    }

    private static let pipelineDateFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    private func persist<T: Encodable>(_ value: T, key: String) {
        guard let data = try? JSONEncoder().encode(value) else { return }
        userDefaults.set(data, forKey: key)
    }

    private func restore<T: Decodable>(_ type: T.Type, key: String) -> T? {
        guard let data = userDefaults.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }
}
