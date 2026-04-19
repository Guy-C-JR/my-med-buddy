/*
 APIService
 Shared HTTP client for My Med Buddy backend communication.
*/

import Foundation

final class APIService {
    static let shared = APIService()

    private let session: URLSession
    private(set) var baseURL: URL

    init(baseURL: URL = APIService.defaultBaseURL, session: URLSession = .shared) {
        self.baseURL = baseURL
        self.session = session
    }

    func configure(baseURL: URL) {
        self.baseURL = baseURL
    }

    func post<T: Decodable>(endpoint: String, body: [String: Any]) async throws -> T {
        let url = try url(for: endpoint, queryItems: [])
        let requestBody: Data

        do {
            requestBody = try JSONSerialization.data(withJSONObject: body, options: [])
        } catch {
            throw APIError.encodingFailed
        }

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = timeoutInterval(for: endpoint)
        request.httpBody = requestBody

        return try await execute(request)
    }

    func postWithQuery<T: Decodable>(endpoint: String, queryItems: [URLQueryItem]) async throws -> T {
        let url = try url(for: endpoint, queryItems: queryItems)
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = timeoutInterval(for: endpoint)
        return try await execute(request)
    }

    func postMultipart<T: Decodable>(
        endpoint: String,
        fields: [String: String],
        fileField: String,
        fileName: String,
        mimeType: String,
        fileData: Data
    ) async throws -> T {
        let url = try url(for: endpoint, queryItems: [])
        let boundary = "Boundary-\(UUID().uuidString)"

        var body = Data()
        for (key, value) in fields {
            body.append("--\(boundary)\r\n")
            body.append("Content-Disposition: form-data; name=\"\(key)\"\r\n\r\n")
            body.append("\(value)\r\n")
        }
        body.append("--\(boundary)\r\n")
        body.append("Content-Disposition: form-data; name=\"\(fileField)\"; filename=\"\(fileName)\"\r\n")
        body.append("Content-Type: \(mimeType)\r\n\r\n")
        body.append(fileData)
        body.append("\r\n")
        body.append("--\(boundary)--\r\n")

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = timeoutInterval(for: endpoint)
        request.httpBody = body

        return try await execute(request)
    }

    func get<T: Decodable>(endpoint: String, queryItems: [URLQueryItem] = []) async throws -> T {
        let url = try url(for: endpoint, queryItems: queryItems)
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = timeoutInterval(for: endpoint)

        return try await execute(request)
    }

    private func execute<T: Decodable>(_ request: URLRequest) async throws -> T {
        let data: Data
        let response: URLResponse

        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw APIError.networkError(error.localizedDescription)
        }

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }

        guard (200...299).contains(httpResponse.statusCode) else {
            throw APIError.serverError(
                statusCode: httpResponse.statusCode,
                message: parseErrorMessage(from: data) ?? HTTPURLResponse.localizedString(forStatusCode: httpResponse.statusCode)
            )
        }

        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let value = try container.decode(String.self)
            if let parsed = APIService.iso8601WithFractional.date(from: value) ?? APIService.iso8601Basic.date(from: value) {
                return parsed
            }
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Invalid ISO8601 date: \(value)")
        }

        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.decodingFailed(error.localizedDescription)
        }
    }

    private func url(for endpoint: String, queryItems: [URLQueryItem]) throws -> URL {
        let resolved = try resolvedURL(for: endpoint)
        guard !queryItems.isEmpty else { return resolved }

        guard var components = URLComponents(url: resolved, resolvingAgainstBaseURL: false) else {
            throw APIError.invalidURL
        }
        components.queryItems = queryItems

        guard let urlWithQuery = components.url else {
            throw APIError.invalidURL
        }
        return urlWithQuery
    }

    private func resolvedURL(for endpoint: String) throws -> URL {
        if let absoluteURL = URL(string: endpoint), absoluteURL.scheme != nil {
            return absoluteURL
        }

        let normalizedPath = endpoint.hasPrefix("/") ? String(endpoint.dropFirst()) : endpoint
        guard !normalizedPath.isEmpty else {
            throw APIError.invalidURL
        }
        return baseURL.appendingPathComponent(normalizedPath)
    }

    private func parseErrorMessage(from data: Data) -> String? {
        guard
            let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else {
            return String(data: data, encoding: .utf8)
        }

        if let detail = object["detail"] as? String, !detail.isEmpty { return detail }
        if let message = object["message"] as? String, !message.isEmpty { return message }
        if let error = object["error"] as? String, !error.isEmpty { return error }
        return String(data: data, encoding: .utf8)
    }

    private func timeoutInterval(for endpoint: String) -> TimeInterval {
        let normalized = endpoint.lowercased()
        if normalized.contains("/assistant/query") || normalized.contains("/assistant/voice_query") {
            return APIService.assistantTimeoutSeconds
        }
        if normalized.contains("/assistant/speak") {
            return APIService.speechTimeoutSeconds
        }
        return APIService.defaultTimeoutSeconds
    }

    private static var defaultBaseURL: URL {
        if let envURL = ProcessInfo.processInfo.environment["MEDBUDDY_API_BASE_URL"],
           let parsed = URL(string: envURL) {
            return parsed
        }
        return URL(string: "http://127.0.0.1:8000")!
    }

    private static let iso8601WithFractional: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    private static let iso8601Basic: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter
    }()

    private static let defaultTimeoutSeconds: TimeInterval = {
        if let raw = ProcessInfo.processInfo.environment["MEDBUDDY_API_TIMEOUT_SECONDS"],
           let parsed = TimeInterval(raw), parsed > 0 {
            return parsed
        }
        return 45
    }()

    private static let assistantTimeoutSeconds: TimeInterval = {
        if let raw = ProcessInfo.processInfo.environment["MEDBUDDY_ASSISTANT_TIMEOUT_SECONDS"],
           let parsed = TimeInterval(raw), parsed > 0 {
            return parsed
        }
        return 240
    }()

    private static let speechTimeoutSeconds: TimeInterval = {
        if let raw = ProcessInfo.processInfo.environment["MEDBUDDY_SPEECH_TIMEOUT_SECONDS"],
           let parsed = TimeInterval(raw), parsed > 0 {
            return parsed
        }
        return 90
    }()
}

private extension Data {
    mutating func append(_ string: String) {
        if let data = string.data(using: .utf8) {
            append(data)
        }
    }
}

enum APIError: Error, LocalizedError {
    case invalidURL
    case invalidResponse
    case invalidData
    case encodingFailed
    case networkError(String)
    case serverError(statusCode: Int, message: String)
    case decodingFailed(String)

    var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "Invalid API URL."
        case .invalidResponse:
            return "Received an invalid response from the server."
        case .invalidData:
            return "The provided data is invalid."
        case .encodingFailed:
            return "Failed to encode request body."
        case .networkError(let message):
            return "Network error: \(message)"
        case .serverError(let statusCode, let message):
            return "Server error (\(statusCode)): \(message)"
        case .decodingFailed(let message):
            return "Failed to parse server response: \(message)"
        }
    }
}
