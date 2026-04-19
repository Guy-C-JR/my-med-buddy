/*
 DataFlowContracts
 API contracts for secure app-data ingestion and EVE-orchestrated foundation model access.
*/

import Foundation

struct AppDataIngestAcknowledgement: Codable, Hashable {
    let eventID: String
    let userHash: String
    let checksumSHA256: String
    let storedAt: String

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case userHash = "user_hash"
        case checksumSHA256 = "checksum_sha256"
        case storedAt = "stored_at"
    }
}

struct FoundationModelGatewayHealth: Codable, Hashable {
    let orchestrator: String
    let orchestrationEnforced: Bool
    let modelGateway: ModelGatewayStatus

    struct ModelGatewayStatus: Codable, Hashable {
        let enabled: Bool
        let ready: Bool
        let status: String
        let modelName: String?
        let timestamp: String?

        enum CodingKeys: String, CodingKey {
            case enabled
            case ready
            case status
            case modelName = "model_name"
            case timestamp
        }
    }

    private enum CodingKeys: String, CodingKey {
        case orchestrator
        case orchestrationEnforced = "orchestration_enforced"
        case modelGateway = "model_gateway"
    }

    // Backward-compatible decode for older flat gateway payloads.
    private enum LegacyCodingKeys: String, CodingKey {
        case enabled
        case ready
        case status
        case modelName = "model_name"
        case timestamp
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        orchestrator = try container.decodeIfPresent(String.self, forKey: .orchestrator) ?? "eve"
        orchestrationEnforced = try container.decodeIfPresent(Bool.self, forKey: .orchestrationEnforced) ?? true

        if let nested = try container.decodeIfPresent(ModelGatewayStatus.self, forKey: .modelGateway) {
            modelGateway = nested
            return
        }

        let legacy = try decoder.container(keyedBy: LegacyCodingKeys.self)
        modelGateway = ModelGatewayStatus(
            enabled: try legacy.decodeIfPresent(Bool.self, forKey: .enabled) ?? false,
            ready: try legacy.decodeIfPresent(Bool.self, forKey: .ready) ?? false,
            status: try legacy.decodeIfPresent(String.self, forKey: .status) ?? "unknown",
            modelName: try legacy.decodeIfPresent(String.self, forKey: .modelName),
            timestamp: try legacy.decodeIfPresent(String.self, forKey: .timestamp)
        )
    }
}

struct FoundationModelGatewayQueryResponse: Codable, Hashable {
    let interactionID: String
    let text: String
    let confidence: Double
    let source: String
    let usedGateway: Bool

    enum CodingKeys: String, CodingKey {
        case interactionID = "interaction_id"
        case text
        case confidence
        case source
        case usedGateway = "used_gateway"
    }
}

struct FoundationModelGatewayFeedbackResponse: Codable, Hashable {
    let queuedForTraining: Bool
    let queuePath: String?
    let feedbackID: String?
    let storedAt: String?

    enum CodingKeys: String, CodingKey {
        case queuedForTraining = "queued_for_training"
        case queuePath = "queue_path"
        case feedbackID = "feedback_id"
        case storedAt = "stored_at"
    }
}

// Backward aliases for any remaining legacy call sites.
typealias JarvisGatewayHealth = FoundationModelGatewayHealth
typealias JarvisGatewayQueryResponse = FoundationModelGatewayQueryResponse
typealias JarvisGatewayFeedbackResponse = FoundationModelGatewayFeedbackResponse

struct BackendHealthSnapshot: Codable, Hashable {
    let status: String
    let timestamp: String
    let version: String
}

struct KnowledgeBaseStatusSnapshot: Codable, Hashable {
    let ready: Bool
    let dbPath: String?
    let tables: [String: Int]
    let externalSources: ExternalSources

    struct ExternalSources: Codable, Hashable {
        let rxnormEnabled: Bool
        let openfdaEnabled: Bool
        let clinicalTrialsEnabled: Bool

        enum CodingKeys: String, CodingKey {
            case rxnormEnabled = "rxnorm_enabled"
            case openfdaEnabled = "openfda_enabled"
            case clinicalTrialsEnabled = "clinical_trials_enabled"
        }
    }

    enum CodingKeys: String, CodingKey {
        case ready
        case dbPath = "db_path"
        case tables
        case externalSources = "external_sources"
    }
}

struct InteractionMatrixEdge: Codable, Hashable {
    let severity: String?
    let description: String?
    let source: String?
}

struct InteractionMatrixSnapshot: Codable, Hashable {
    let medications: [String]
    let interactionCount: Int
    let matrix: [String: [String: InteractionMatrixEdge]]
    let generatedFrom: String?
    let includedExternal: Bool

    enum CodingKeys: String, CodingKey {
        case medications
        case interactionCount = "interaction_count"
        case matrix
        case generatedFrom = "generated_from"
        case includedExternal = "included_external"
    }
}

struct DrugTrialsSnapshot: Codable, Hashable {
    let drugName: String
    let count: Int
    let results: [ClinicalTrialSummary]

    enum CodingKeys: String, CodingKey {
        case drugName = "drug_name"
        case count
        case results
    }
}

struct ClinicalTrialSummary: Codable, Hashable, Identifiable {
    let nctID: String?
    let title: String?
    let overallStatus: String?
    let phase: String?
    let conditions: [String]
    let source: String?

    var id: String {
        if let nctID, !nctID.isEmpty {
            return nctID
        }
        return "\(title ?? "trial")|\(overallStatus ?? "unknown")"
    }

    enum CodingKeys: String, CodingKey {
        case nctID = "nct_id"
        case title
        case overallStatus = "overall_status"
        case phase
        case conditions
        case source
    }
}

extension APIService {
    func backendHealthSnapshot() async throws -> BackendHealthSnapshot {
        try await get(endpoint: "/health")
    }

    func backendKnowledgeBaseStatus() async throws -> KnowledgeBaseStatusSnapshot {
        try await get(endpoint: "/api/v1/kb/status")
    }

    func backendInteractionMatrix(
        medications: [String],
        includeExternal: Bool = false
    ) async throws -> InteractionMatrixSnapshot {
        let endpoint = "/api/v1/interactions/matrix"
        let body: [String: Any] = [
            "medications": medications,
            "include_external": includeExternal
        ]
        return try await post(endpoint: endpoint, body: body)
    }

    func backendDrugTrials(
        drugName: String,
        limit: Int = 5
    ) async throws -> DrugTrialsSnapshot {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-._~"))
        let encoded = drugName.addingPercentEncoding(withAllowedCharacters: allowed) ?? drugName
        let endpoint = "/api/v1/drugs/\(encoded)/trials"
        let queryItems = [URLQueryItem(name: "limit", value: String(limit))]
        return try await get(endpoint: endpoint, queryItems: queryItems)
    }

    func ingestAppData(
        userID: String,
        eventType: String,
        payload: [String: Any],
        source: String = "ios-app",
        schemaVersion: String = "1.0"
    ) async throws -> AppDataIngestAcknowledgement {
        let endpoint = "/api/v1/data/ingest"
        let body: [String: Any] = [
            "user_id": userID,
            "event_type": eventType,
            "payload": payload,
            "source": source,
            "schema_version": schemaVersion
        ]
        return try await post(endpoint: endpoint, body: body)
    }

    func backendEHRConnect(
        provider: EHRProvider,
        userID: String? = nil
    ) async throws -> EHRConnectionSession {
        let endpoint = "/api/v1/ehr/\(provider.apiSlug)/connect"
        var body: [String: Any] = [:]
        if let userID, !userID.isEmpty {
            body["user_id"] = userID
        }
        return try await post(endpoint: endpoint, body: body)
    }

    func backendEHRConditions(
        provider: EHRProvider,
        patientID: String
    ) async throws -> [FHIRConditionResource] {
        let endpoint = "/api/v1/ehr/\(provider.apiSlug)/conditions"
        let query = [URLQueryItem(name: "patient_id", value: patientID)]
        return try await get(endpoint: endpoint, queryItems: query)
    }

    func foundationGatewayHealth() async throws -> FoundationModelGatewayHealth {
        try await get(endpoint: "/api/v1/model/foundation/health")
    }

    func foundationGatewayQuery(
        prompt: String,
        userID: String? = nil,
        context: [String: String] = [:]
    ) async throws -> FoundationModelGatewayQueryResponse {
        let endpoint = "/api/v1/model/foundation/query"
        var body: [String: Any] = [
            "prompt": prompt,
            "context": context
        ]
        if let userID, !userID.isEmpty {
            body["user_id"] = userID
        }
        return try await post(endpoint: endpoint, body: body)
    }

    func foundationGatewayFeedback(
        interactionID: String,
        userID: String? = nil,
        rating: Int,
        correction: String? = nil,
        metadata: [String: String] = [:]
    ) async throws -> FoundationModelGatewayFeedbackResponse {
        let endpoint = "/api/v1/model/foundation/feedback"
        var body: [String: Any] = [
            "interaction_id": interactionID,
            "rating": rating,
            "metadata": metadata
        ]
        if let userID, !userID.isEmpty {
            body["user_id"] = userID
        }
        if let correction, !correction.isEmpty {
            body["correction"] = correction
        }
        return try await post(endpoint: endpoint, body: body)
    }

    // Legacy wrappers kept while iOS transitions away from JARVIS naming.
    func jarvisGatewayHealth() async throws -> JarvisGatewayHealth {
        try await foundationGatewayHealth()
    }

    func jarvisGatewayQuery(
        prompt: String,
        userID: String? = nil,
        context: [String: String] = [:]
    ) async throws -> JarvisGatewayQueryResponse {
        try await foundationGatewayQuery(prompt: prompt, userID: userID, context: context)
    }

    func jarvisGatewayFeedback(
        interactionID: String,
        userID: String? = nil,
        rating: Int,
        correction: String? = nil,
        metadata: [String: String] = [:]
    ) async throws -> JarvisGatewayFeedbackResponse {
        try await foundationGatewayFeedback(
            interactionID: interactionID,
            userID: userID,
            rating: rating,
            correction: correction,
            metadata: metadata
        )
    }
}
