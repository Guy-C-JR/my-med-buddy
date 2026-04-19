/*
 Profile models for diagnosis tracking, EHR sync, and adherence gamification.
*/

import Foundation

enum DiagnosisCodingSystem: String, Codable, CaseIterable, Identifiable {
    case icd10 = "ICD-10-CM"
    case snomed = "SNOMED CT"
    case custom = "Custom"

    var id: String { rawValue }
}

enum DiagnosisSource: String, Codable, CaseIterable, Identifiable {
    case manual = "Manual Entry"
    case epic = "Epic Sync"
    case cerner = "Cerner Sync"
    case athenahealth = "athenahealth Sync"
    case allscripts = "Allscripts Sync"

    var id: String { rawValue }
}

struct DiagnosisCodeEntry: Identifiable, Codable, Hashable {
    let id: UUID
    var code: String
    var title: String
    var codingSystem: DiagnosisCodingSystem
    var source: DiagnosisSource
    var dateAdded: Date

    init(
        id: UUID = UUID(),
        code: String,
        title: String,
        codingSystem: DiagnosisCodingSystem = .icd10,
        source: DiagnosisSource = .manual,
        dateAdded: Date = Date()
    ) {
        self.id = id
        self.code = code
        self.title = title
        self.codingSystem = codingSystem
        self.source = source
        self.dateAdded = dateAdded
    }
}

enum EHRProvider: String, Codable, CaseIterable, Identifiable {
    case epic = "Epic"
    case cerner = "Cerner"
    case athenahealth = "athenahealth"
    case allscripts = "Allscripts"

    var id: String { rawValue }

    var apiSlug: String {
        switch self {
        case .epic: return "epic"
        case .cerner: return "cerner"
        case .athenahealth: return "athenahealth"
        case .allscripts: return "allscripts"
        }
    }

    var sourceType: DiagnosisSource {
        switch self {
        case .epic: return .epic
        case .cerner: return .cerner
        case .athenahealth: return .athenahealth
        case .allscripts: return .allscripts
        }
    }
}

struct EHRSyncConnection: Identifiable, Codable, Hashable {
    var id: String { provider.rawValue }
    var provider: EHRProvider
    var isConnected: Bool
    var lastSyncAt: Date?
    var patientID: String?
    var patientDisplayName: String?
    var authExpiresAt: Date?

    init(
        provider: EHRProvider,
        isConnected: Bool = false,
        lastSyncAt: Date? = nil,
        patientID: String? = nil,
        patientDisplayName: String? = nil,
        authExpiresAt: Date? = nil
    ) {
        self.provider = provider
        self.isConnected = isConnected
        self.lastSyncAt = lastSyncAt
        self.patientID = patientID
        self.patientDisplayName = patientDisplayName
        self.authExpiresAt = authExpiresAt
    }
}

struct AdherenceQuest: Identifiable, Codable, Hashable {
    let id: UUID
    var title: String
    var subtitle: String
    var progress: Int
    var target: Int
    var rewardXP: Int

    init(id: UUID = UUID(), title: String, subtitle: String, progress: Int, target: Int, rewardXP: Int) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.progress = progress
        self.target = target
        self.rewardXP = rewardXP
    }

    var isCompleted: Bool {
        progress >= target
    }

    var completionFraction: Double {
        guard target > 0 else { return 0 }
        return min(Double(progress) / Double(target), 1.0)
    }
}

struct WeeklyAdherenceScore: Codable, Hashable {
    var weekStart: Date
    var weekEnd: Date
    var expectedDoses: Int
    var loggedDoses: Int
    var takenDoses: Int
    var streakDays: Int
    var totalXP: Int
    var quests: [AdherenceQuest]

    var adherencePercent: Int {
        guard expectedDoses > 0 else { return 0 }
        let ratio = Double(takenDoses) / Double(expectedDoses)
        return Int((ratio * 100.0).rounded())
    }

    var level: Int {
        max(1, (totalXP / 100) + 1)
    }
}
