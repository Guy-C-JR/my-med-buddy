/*
 FoundationModelService
 Scaffolding layer for connecting the app to the EVE-orchestrated foundation model gateway.
*/

import Foundation

actor FoundationModelService {
    private let apiService: APIService
    private let userDefaults: UserDefaults
    private let modelUserIDKey = "foundationModel.userID"

    init(apiService: APIService = .shared, userDefaults: UserDefaults = .standard) {
        self.apiService = apiService
        self.userDefaults = userDefaults
    }

    func healthStatus() async throws -> FoundationModelGatewayHealth {
        try await apiService.foundationGatewayHealth()
    }

    func sendPrompt(_ prompt: String, context: [String: String] = [:]) async throws -> FoundationModelGatewayQueryResponse {
        try await apiService.foundationGatewayQuery(
            prompt: prompt,
            userID: modelUserID(),
            context: context
        )
    }

    func submitFeedback(
        interactionID: String,
        rating: Int,
        correction: String? = nil,
        metadata: [String: String] = [:]
    ) async throws -> FoundationModelGatewayFeedbackResponse {
        try await apiService.foundationGatewayFeedback(
            interactionID: interactionID,
            userID: modelUserID(),
            rating: rating,
            correction: correction,
            metadata: metadata
        )
    }

    private func modelUserID() -> String {
        if let existing = userDefaults.string(forKey: modelUserIDKey), !existing.isEmpty {
            return existing
        }
        let generated = "ios-model-\(UUID().uuidString.lowercased())"
        userDefaults.set(generated, forKey: modelUserIDKey)
        return generated
    }
}
