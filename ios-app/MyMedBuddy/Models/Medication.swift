/*
 Medication Model
 Core data models for medication tracking and management.
*/

import Foundation
import SwiftUI

// MARK: - Medication Model

struct Medication: Identifiable, Codable, Hashable {
    let id: UUID
    var name: String
    var genericName: String
    var brandNames: [String]
    var drugClass: String

    // Dosage information
    var dosage: String
    var dosageUnit: DosageUnit
    var frequency: MedicationFrequency
    var route: AdministrationRoute

    // Visual identification
    var pillColor: String?
    var pillShape: String?
    var pillImprint: String?
    var imageData: Data?

    // Schedule
    var scheduledTimes: [Date]
    var startDate: Date
    var endDate: Date?
    var asNeeded: Bool

    // Medical information
    var indication: String?
    var prescribedBy: String?
    var pharmacy: String?
    var refillsRemaining: Int?
    var expirationDate: Date?

    // Tracking
    var isActive: Bool
    var createdAt: Date
    var updatedAt: Date
    var source: MedicationSource?
    var sourceDocumentID: String?
    var scanConfidence: Double?
    var extractionWarnings: [String]?
    var sourceTextRaw: String?
    var sourceQRURLs: [String]?
    var importAuditID: String?
    var normalizationSource: String?
    var normalizationIdentifier: String?
    var normalizationMatchType: String?

    // Side effects and interactions (populated from API)
    var knownSideEffects: [SideEffect]?
    var interactions: [DrugInteraction]?

    init(
        id: UUID = UUID(),
        name: String,
        genericName: String = "",
        brandNames: [String] = [],
        drugClass: String = "",
        dosage: String,
        dosageUnit: DosageUnit = .mg,
        frequency: MedicationFrequency = .daily,
        route: AdministrationRoute = .oral,
        scheduledTimes: [Date] = [],
        startDate: Date = Date(),
        endDate: Date? = nil,
        asNeeded: Bool = false,
        indication: String? = nil,
        isActive: Bool = true,
        source: MedicationSource? = nil,
        sourceDocumentID: String? = nil,
        scanConfidence: Double? = nil,
        extractionWarnings: [String]? = nil,
        sourceTextRaw: String? = nil,
        sourceQRURLs: [String]? = nil,
        importAuditID: String? = nil,
        normalizationSource: String? = nil,
        normalizationIdentifier: String? = nil,
        normalizationMatchType: String? = nil
    ) {
        self.id = id
        self.name = name
        self.genericName = genericName
        self.brandNames = brandNames
        self.drugClass = drugClass
        self.dosage = dosage
        self.dosageUnit = dosageUnit
        self.frequency = frequency
        self.route = route
        self.scheduledTimes = scheduledTimes
        self.startDate = startDate
        self.endDate = endDate
        self.asNeeded = asNeeded
        self.indication = indication
        self.isActive = isActive
        self.createdAt = Date()
        self.updatedAt = Date()
        self.source = source
        self.sourceDocumentID = sourceDocumentID
        self.scanConfidence = scanConfidence
        self.extractionWarnings = extractionWarnings
        self.sourceTextRaw = sourceTextRaw
        self.sourceQRURLs = sourceQRURLs
        self.importAuditID = importAuditID
        self.normalizationSource = normalizationSource
        self.normalizationIdentifier = normalizationIdentifier
        self.normalizationMatchType = normalizationMatchType
    }
}

// MARK: - Supporting Enums

enum DosageUnit: String, Codable, CaseIterable {
    case mg = "mg"
    case mcg = "mcg"
    case g = "g"
    case ml = "mL"
    case units = "units"
    case tablets = "tablets"
    case capsules = "capsules"
    case drops = "drops"
    case puffs = "puffs"
    case patches = "patches"

    var displayName: String {
        rawValue
    }
}

enum MedicationFrequency: String, Codable, CaseIterable {
    case asNeeded = "As Needed"
    case daily = "Once Daily"
    case twiceDaily = "Twice Daily"
    case threeTimesDaily = "Three Times Daily"
    case fourTimesDaily = "Four Times Daily"
    case everyOtherDay = "Every Other Day"
    case weekly = "Weekly"
    case biweekly = "Biweekly"
    case monthly = "Monthly"
    case custom = "Custom"

    var timesPerDay: Int {
        switch self {
        case .asNeeded: return 0
        case .daily: return 1
        case .twiceDaily: return 2
        case .threeTimesDaily: return 3
        case .fourTimesDaily: return 4
        case .everyOtherDay: return 1
        case .weekly: return 1
        case .biweekly: return 1
        case .monthly: return 1
        case .custom: return 0
        }
    }
}

enum AdministrationRoute: String, Codable, CaseIterable {
    case oral = "Oral"
    case sublingual = "Sublingual"
    case topical = "Topical"
    case injection = "Injection"
    case inhalation = "Inhalation"
    case rectal = "Rectal"
    case ophthalmic = "Eye Drops"
    case otic = "Ear Drops"
    case nasal = "Nasal"
    case transdermal = "Patch"
    case intravenous = "IV"

    var icon: String {
        switch self {
        case .oral: return "pills.fill"
        case .sublingual: return "mouth.fill"
        case .topical: return "hand.raised.fill"
        case .injection: return "syringe.fill"
        case .inhalation: return "lungs.fill"
        case .rectal: return "pill.fill"
        case .ophthalmic: return "eye.fill"
        case .otic: return "ear.fill"
        case .nasal: return "nose.fill"
        case .transdermal: return "bandage.fill"
        case .intravenous: return "drop.fill"
        }
    }
}

enum MedicationSource: String, Codable, CaseIterable, Hashable {
    case manual
    case scannedDocument = "scanned_document"
    case bottleScan = "bottle_scan"
    case barcodeScan = "barcode_scan"
    case ehrSync = "ehr_sync"
}

// MARK: - Side Effect Model

struct SideEffect: Identifiable, Codable, Hashable {
    let id: UUID
    var name: String
    var severity: Severity
    var frequency: Frequency
    var description: String?

    enum Severity: String, Codable, CaseIterable {
        case mild = "Mild"
        case moderate = "Moderate"
        case severe = "Severe"
        case lifeThreatening = "Life-Threatening"

        var color: Color {
            switch self {
            case .mild: return .green
            case .moderate: return .yellow
            case .severe: return .orange
            case .lifeThreatening: return .red
            }
        }
    }

    enum Frequency: String, Codable, CaseIterable {
        case veryCommon = "Very Common (>10%)"
        case common = "Common (1-10%)"
        case uncommon = "Uncommon (0.1-1%)"
        case rare = "Rare (<0.1%)"
        case veryRare = "Very Rare (<0.01%)"
    }
}

// MARK: - Drug Interaction Model

struct DrugInteraction: Identifiable, Codable, Hashable {
    let id: UUID
    var drug1Name: String
    var drug2Name: String
    var severity: Severity
    var description: String
    var mechanism: String?
    var clinicalEffects: String?
    var management: String?
    var source: String

    enum Severity: String, Codable, CaseIterable {
        case major = "Major"
        case moderate = "Moderate"
        case minor = "Minor"
        case contraindicated = "Contraindicated"

        var color: Color {
            switch self {
            case .major: return .red
            case .moderate: return .orange
            case .minor: return .yellow
            case .contraindicated: return .purple
            }
        }

        var icon: String {
            switch self {
            case .major: return "exclamationmark.triangle.fill"
            case .moderate: return "exclamationmark.circle.fill"
            case .minor: return "info.circle.fill"
            case .contraindicated: return "xmark.octagon.fill"
            }
        }
    }
}

// MARK: - Medication Log Entry

struct MedicationLogEntry: Identifiable, Codable {
    let id: UUID
    let medicationId: UUID
    let medicationName: String
    let dosage: String
    let scheduledTime: Date
    let actualTime: Date?
    let status: Status
    var notes: String?
    let createdAt: Date

    enum Status: String, Codable, CaseIterable {
        case taken = "Taken"
        case skipped = "Skipped"
        case missed = "Missed"
        case pending = "Pending"

        var color: Color {
            switch self {
            case .taken: return .green
            case .skipped: return .gray
            case .missed: return .red
            case .pending: return .blue
            }
        }

        var icon: String {
            switch self {
            case .taken: return "checkmark.circle.fill"
            case .skipped: return "arrow.right.circle.fill"
            case .missed: return "xmark.circle.fill"
            case .pending: return "clock.fill"
            }
        }
    }

    init(
        id: UUID = UUID(),
        medicationId: UUID,
        medicationName: String,
        dosage: String,
        scheduledTime: Date,
        actualTime: Date? = nil,
        status: Status = .pending,
        notes: String? = nil
    ) {
        self.id = id
        self.medicationId = medicationId
        self.medicationName = medicationName
        self.dosage = dosage
        self.scheduledTime = scheduledTime
        self.actualTime = actualTime
        self.status = status
        self.notes = notes
        self.createdAt = Date()
    }
}

// MARK: - Medication Reminder

struct MedicationReminder: Identifiable, Codable {
    let id: UUID
    let medicationId: UUID
    var time: Date
    var isEnabled: Bool
    var soundName: String
    var useVibration: Bool
    var repeatInterval: RepeatInterval
    var notificationId: String?

    enum RepeatInterval: String, Codable, CaseIterable {
        case none = "None"
        case daily = "Daily"
        case every4Hours = "Every 4 Hours"
        case every6Hours = "Every 6 Hours"
        case every8Hours = "Every 8 Hours"
        case every12Hours = "Every 12 Hours"
        case weekdays = "Weekdays"
        case weekends = "Weekends"
        case weekly = "Weekly"
        case custom = "Custom"
    }

    // Available notification sounds
    static let availableSounds = [
        "Default",
        "Gentle Chime",
        "Bell",
        "Alert",
        "Ping",
        "Pop",
        "Reminder",
        "Soft Alert",
        "Medical",
        "Care"
    ]
}

// MARK: - Extensions

extension Medication {
    // Get next scheduled time
    var nextScheduledTime: Date? {
        let now = Date()
        return scheduledTimes
            .map { time in
                // Combine today's date with the scheduled time
                var components = Calendar.current.dateComponents([.hour, .minute], from: time)
                components.year = Calendar.current.component(.year, from: now)
                components.month = Calendar.current.component(.month, from: now)
                components.day = Calendar.current.component(.day, from: now)
                return Calendar.current.date(from: components) ?? time
            }
            .filter { $0 > now }
            .min()
    }

    // Format dosage string
    var formattedDosage: String {
        "\(dosage) \(dosageUnit.displayName)"
    }

    // Check if medication is due today
    var isDueToday: Bool {
        guard isActive else { return false }
        if asNeeded { return true }

        switch frequency {
        case .everyOtherDay:
            let days = Calendar.current.dateComponents([.day], from: startDate, to: Date()).day ?? 0
            return days % 2 == 0
        case .weekly:
            return Calendar.current.component(.weekday, from: startDate) ==
                   Calendar.current.component(.weekday, from: Date())
        default:
            return true
        }
    }
}
