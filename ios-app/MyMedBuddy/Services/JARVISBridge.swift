//
//  JARVISBridge.swift
//  MyMedBuddy
//
//  WebSocket bridge to connect iOS app with Unity JARVIS Avatar
//  Sends speech text and emotions, receives state updates
//

import Foundation
import Combine

// MARK: - Message Types

struct JARVISMessage: Decodable {
    let type: String
}

struct SpeakMessage: Encodable {
    let type: String = "speak"
    let text: String
}

struct EmotionMessage: Encodable {
    let type: String = "emotion"
    let emotion: String
    let intensity: Float
}

struct StateMessage: Codable {
    let type: String
    let state: String

    init(type: String = "state", state: String) {
        self.type = type
        self.state = state
    }
}

struct RegisterMessage: Encodable {
    let type: String = "register"
    let client_type: String
}

// MARK: - JARVIS Bridge

class JARVISBridge: NSObject, ObservableObject {
    static let shared = JARVISBridge()

    // MARK: - Published State
    @Published var isConnected: Bool = false
    @Published var currentState: String = "idle"
    @Published var lastError: String?

    // MARK: - Configuration
    private var serverURL: URL
    private var webSocketTask: URLSessionWebSocketTask?
    private var pingTimer: Timer?
    private var reconnectAttempts = 0
    private let maxReconnectAttempts = 5
    private let reconnectDelay: TimeInterval = 3.0

    // Callbacks
    var onStateChanged: ((String) -> Void)?
    var onConnected: (() -> Void)?
    var onDisconnected: (() -> Void)?

    // MARK: - Initialization

    private override init() {
        // Default to localhost - change for production
        self.serverURL = URL(string: "ws://localhost:8765")!
        super.init()
    }

    /// Configure the server URL
    func configure(host: String, port: Int = 8765) {
        self.serverURL = URL(string: "ws://\(host):\(port)")!
    }

    // MARK: - Connection Management

    /// Connect to the JARVIS bridge server
    func connect() {
        guard webSocketTask == nil else { return }

        print("[JARVISBridge] Connecting to \(serverURL)...")

        let session = URLSession(configuration: .default)
        webSocketTask = session.webSocketTask(with: serverURL)
        webSocketTask?.resume()

        // Start receiving messages
        receiveMessage()

        // Register as iOS client
        Task {
            try? await Task.sleep(nanoseconds: 500_000_000) // 0.5s delay
            await register()
        }

        // Start ping timer
        startPingTimer()

        isConnected = true
        reconnectAttempts = 0
        onConnected?()

        print("[JARVISBridge] Connected!")
    }

    /// Disconnect from the server
    func disconnect() {
        print("[JARVISBridge] Disconnecting...")

        pingTimer?.invalidate()
        pingTimer = nil

        webSocketTask?.cancel(with: .normalClosure, reason: nil)
        webSocketTask = nil

        isConnected = false
        onDisconnected?()
    }

    /// Register this client with the server
    private func register() async {
        let message = RegisterMessage(client_type: "ios")
        await send(message)
    }

    // MARK: - Message Sending

    /// Send text for JARVIS to speak (generates visemes on server)
    func speak(_ text: String) async {
        print("[JARVISBridge] Speak: \(text.prefix(50))...")
        let message = SpeakMessage(text: text)
        await send(message)
    }

    /// Set JARVIS emotion/expression
    func setEmotion(_ emotion: String, intensity: Float = 0.8) async {
        print("[JARVISBridge] Emotion: \(emotion) (\(intensity))")
        let message = EmotionMessage(emotion: emotion, intensity: intensity)
        await send(message)
    }

    /// Set JARVIS state
    func setState(_ state: String) async {
        print("[JARVISBridge] State: \(state)")
        let message = StateMessage(state: state)
        await send(message)
    }

    /// Generic send method
    private func send<T: Encodable>(_ message: T) async {
        guard let webSocketTask = webSocketTask else {
            print("[JARVISBridge] Not connected, cannot send")
            return
        }

        do {
            let data = try JSONEncoder().encode(message)
            let string = String(data: data, encoding: .utf8)!
            try await webSocketTask.send(.string(string))
        } catch {
            print("[JARVISBridge] Send error: \(error)")
            handleDisconnection()
        }
    }

    // MARK: - Message Receiving

    private func receiveMessage() {
        webSocketTask?.receive { [weak self] result in
            switch result {
            case .success(let message):
                switch message {
                case .string(let text):
                    self?.processMessage(text)
                case .data(let data):
                    if let text = String(data: data, encoding: .utf8) {
                        self?.processMessage(text)
                    }
                @unknown default:
                    break
                }

                // Continue receiving
                self?.receiveMessage()

            case .failure(let error):
                print("[JARVISBridge] Receive error: \(error)")
                Task { @MainActor in
                    self?.handleDisconnection()
                }
            }
        }
    }

    private func processMessage(_ json: String) {
        print("[JARVISBridge] Received: \(json.prefix(100))...")

        guard let data = json.data(using: .utf8) else { return }

        do {
            let base = try JSONDecoder().decode(JARVISMessage.self, from: data)

            Task { @MainActor in
                switch base.type {
                case "state":
                    if let stateMsg = try? JSONDecoder().decode(StateMessage.self, from: data) {
                        self.currentState = stateMsg.state
                        self.onStateChanged?(stateMsg.state)
                    }

                case "pong":
                    // Keepalive response
                    break

                default:
                    print("[JARVISBridge] Unknown message type: \(base.type)")
                }
            }
        } catch {
            print("[JARVISBridge] Parse error: \(error)")
        }
    }

    // MARK: - Connection Health

    private func startPingTimer() {
        pingTimer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in
            self?.sendPing()
        }
    }

    private func sendPing() {
        Task {
            await send(["type": "ping"])
        }
    }

    private func handleDisconnection() {
        isConnected = false
        webSocketTask = nil
        pingTimer?.invalidate()
        pingTimer = nil

        onDisconnected?()

        // Auto-reconnect
        if reconnectAttempts < maxReconnectAttempts {
            reconnectAttempts += 1
            print("[JARVISBridge] Reconnecting (attempt \(reconnectAttempts))...")

            Task {
                try? await Task.sleep(nanoseconds: UInt64(reconnectDelay * 1_000_000_000))
                connect()
            }
        } else {
            lastError = "Failed to connect after \(maxReconnectAttempts) attempts"
        }
    }
}

// MARK: - SwiftUI Integration

import SwiftUI

/// Environment key for JARVISBridge
struct JARVISBridgeKey: EnvironmentKey {
    static let defaultValue = JARVISBridge.shared
}

extension EnvironmentValues {
    var jarvisBridge: JARVISBridge {
        get { self[JARVISBridgeKey.self] }
        set { self[JARVISBridgeKey.self] = newValue }
    }
}

// MARK: - Usage Example View Modifier

struct JARVISBridgeConnector: ViewModifier {
    @StateObject private var bridge = JARVISBridge.shared
    let host: String
    let port: Int

    init(host: String = "localhost", port: Int = 8765) {
        self.host = host
        self.port = port
    }

    func body(content: Content) -> some View {
        content
            .environment(\.jarvisBridge, bridge)
            .onAppear {
                bridge.configure(host: host, port: port)
                bridge.connect()
            }
            .onDisappear {
                bridge.disconnect()
            }
    }
}

extension View {
    /// Connect to JARVIS bridge server
    func jarvisBridge(host: String = "localhost", port: Int = 8765) -> some View {
        modifier(JARVISBridgeConnector(host: host, port: port))
    }
}
