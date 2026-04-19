//
//  JARVISOwnerView.swift
//  MyMedBuddy
//
//  OWNER-ONLY JARVIS Interface
//  Connects to Unity Avatar via WebSocket bridge
//  Full voice interaction with real-time lip sync
//

import SwiftUI
import AVFoundation
import Speech

// MARK: - Owner Authentication
class OwnerAuthManager: ObservableObject {
    static let shared = OwnerAuthManager()

    @Published var isOwnerAuthenticated: Bool = false

    private let ownerDeviceIdentifiers: Set<String> = [
        "OWNER_DEVICE_UUID"
    ]

    private let ownerPasscode = "jarvis2026"

    private init() {
        checkDeviceOwnership()
    }

    private func checkDeviceOwnership() {
        #if DEBUG
        isOwnerAuthenticated = true
        #else
        let deviceID = UIDevice.current.identifierForVendor?.uuidString ?? ""
        isOwnerAuthenticated = ownerDeviceIdentifiers.contains(deviceID)
        #endif
    }

    func authenticateWithPasscode(_ passcode: String) -> Bool {
        if passcode == ownerPasscode {
            isOwnerAuthenticated = true
            return true
        }
        return false
    }

    func authenticateWithBiometrics(completion: @escaping (Bool) -> Void) {
        #if DEBUG
        isOwnerAuthenticated = true
        completion(true)
        #else
        completion(false)
        #endif
    }
}

// MARK: - JARVIS Owner View
struct JARVISOwnerView: View {
    @StateObject private var bridge = JARVISBridge.shared
    @StateObject private var ownerAuth = OwnerAuthManager.shared
    @StateObject private var speechSynthesizer = JARVISSpeechSynthesizer()

    @State private var userInput: String = ""
    @State private var isListening: Bool = false
    @State private var conversationHistory: [ConversationMessage] = []
    @State private var showPasscodeEntry: Bool = false
    @State private var passcodeInput: String = ""
    @State private var showSettings: Bool = false

    // Speech recognition
    @State private var speechRecognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    @State private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    @State private var recognitionTask: SFSpeechRecognitionTask?
    @State private var audioEngine = AVAudioEngine()

    // Bridge settings
    @State private var bridgeHost: String = "localhost"
    @State private var bridgePort: String = "8765"

    var body: some View {
        Group {
            if ownerAuth.isOwnerAuthenticated {
                authenticatedView
            } else {
                authenticationView
            }
        }
    }

    // MARK: - Authenticated View
    private var authenticatedView: some View {
        ZStack {
            // Dark background with gradient
            LinearGradient(
                colors: [
                    Color(red: 0.02, green: 0.02, blue: 0.08),
                    Color(red: 0.0, green: 0.05, blue: 0.1)
                ],
                startPoint: .top,
                endPoint: .bottom
            )
            .ignoresSafeArea()

            VStack(spacing: 0) {
                // Header
                headerView

                // Connection status
                connectionStatusBar

                // Avatar area (placeholder for Unity view or SceneKit fallback)
                avatarArea

                // Status
                statusBar

                // Conversation
                conversationView

                // Input
                inputView
            }
        }
        .onAppear {
            connectBridge()
            requestSpeechAuthorization()
            greetOwner()
        }
        .onDisappear {
            stopListening()
            bridge.disconnect()
        }
        .sheet(isPresented: $showSettings) {
            settingsSheet
        }
    }

    // MARK: - Connection Status Bar
    private var connectionStatusBar: some View {
        HStack {
            Circle()
                .fill(bridge.isConnected ? Color.green : Color.red)
                .frame(width: 8, height: 8)

            Text(bridge.isConnected ? "Unity Connected" : "Unity Disconnected")
                .font(.system(size: 10, design: .monospaced))
                .foregroundColor(bridge.isConnected ? .green : .red)

            Spacer()

            Button(action: { showSettings = true }) {
                Image(systemName: "gear")
                    .foregroundColor(.cyan.opacity(0.7))
            }
        }
        .padding(.horizontal)
        .padding(.vertical, 4)
        .background(Color.black.opacity(0.3))
    }

    // MARK: - Avatar Area
    private var avatarArea: some View {
        ZStack {
            // Placeholder for Unity View
            // When Unity is embedded as iOS library, replace this with UnityFramework view

            RoundedRectangle(cornerRadius: 12)
                .fill(Color.black.opacity(0.3))
                .overlay(
                    VStack(spacing: 12) {
                        // Animated JARVIS indicator
                        ZStack {
                            Circle()
                                .stroke(Color.cyan.opacity(0.3), lineWidth: 2)
                                .frame(width: 100, height: 100)

                            Circle()
                                .stroke(Color.cyan, lineWidth: 2)
                                .frame(width: 80, height: 80)
                                .scaleEffect(bridge.currentState == "speaking" ? 1.2 : 1.0)
                                .animation(.easeInOut(duration: 0.5).repeatForever(autoreverses: true), value: bridge.currentState)

                            Image(systemName: "waveform.circle.fill")
                                .font(.system(size: 40))
                                .foregroundColor(.cyan)
                                .opacity(bridge.currentState == "speaking" ? 1 : 0.6)
                        }

                        Text(bridge.isConnected ? "Unity Avatar Active" : "Awaiting Unity Connection")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundColor(.cyan.opacity(0.7))

                        if !bridge.isConnected {
                            Text("Run: python jarvis_server.py")
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundColor(.gray)
                        }
                    }
                )
        }
        .frame(height: UIScreen.main.bounds.height * 0.35)
        .padding(.horizontal)
    }

    // MARK: - Status Bar
    private var statusBar: some View {
        HStack {
            Text("State: \(bridge.currentState.uppercased())")
                .font(.system(size: 12, design: .monospaced))
                .foregroundColor(.cyan.opacity(0.8))

            Spacer()

            // Quick emotion buttons
            HStack(spacing: 8) {
                emotionButton("happy", icon: "face.smiling")
                emotionButton("thinking", icon: "brain")
                emotionButton("concerned", icon: "exclamationmark.triangle")
            }
        }
        .padding(.horizontal)
        .padding(.vertical, 8)
    }

    private func emotionButton(_ emotion: String, icon: String) -> some View {
        Button(action: {
            Task {
                await bridge.setEmotion(emotion)
            }
        }) {
            Image(systemName: icon)
                .font(.system(size: 14))
                .foregroundColor(.cyan.opacity(0.7))
                .padding(6)
                .background(Circle().stroke(Color.cyan.opacity(0.3), lineWidth: 1))
        }
    }

    // MARK: - Authentication View
    private var authenticationView: some View {
        ZStack {
            Color.black.ignoresSafeArea()

            VStack(spacing: 30) {
                Image(systemName: "lock.shield")
                    .font(.system(size: 60))
                    .foregroundColor(.cyan)

                Text("JARVIS ACCESS")
                    .font(.system(size: 24, weight: .bold, design: .monospaced))
                    .foregroundColor(.cyan)

                Text("Owner Authentication Required")
                    .font(.system(size: 14, design: .monospaced))
                    .foregroundColor(.gray)

                if showPasscodeEntry {
                    SecureField("Enter Passcode", text: $passcodeInput)
                        .textFieldStyle(RoundedBorderTextFieldStyle())
                        .frame(width: 200)
                        .onSubmit {
                            _ = ownerAuth.authenticateWithPasscode(passcodeInput)
                        }
                }

                HStack(spacing: 20) {
                    Button("Biometrics") {
                        ownerAuth.authenticateWithBiometrics { _ in }
                    }
                    .buttonStyle(JARVISButtonStyle())

                    Button("Passcode") {
                        showPasscodeEntry.toggle()
                    }
                    .buttonStyle(JARVISButtonStyle())
                }
            }
        }
    }

    // MARK: - Header
    private var headerView: some View {
        HStack {
            HStack(spacing: 8) {
                Circle()
                    .fill(Color.cyan)
                    .frame(width: 10, height: 10)
                    .shadow(color: .cyan, radius: 4)

                Text("J.A.R.V.I.S.")
                    .font(.system(size: 18, weight: .bold, design: .monospaced))
                    .foregroundColor(.cyan)
            }

            Spacer()

            Text("OWNER MODE")
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .foregroundColor(.cyan.opacity(0.5))
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .stroke(Color.cyan.opacity(0.3), lineWidth: 1)
                )
        }
        .padding()
    }

    // MARK: - Conversation View
    private var conversationView: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    ForEach(conversationHistory) { message in
                        ConversationBubble(message: message)
                            .id(message.id)
                    }
                }
                .padding()
            }
            .onChange(of: conversationHistory.count) { _, _ in
                if let lastMessage = conversationHistory.last {
                    withAnimation {
                        proxy.scrollTo(lastMessage.id, anchor: .bottom)
                    }
                }
            }
        }
        .frame(maxHeight: 180)
    }

    // MARK: - Input View
    private var inputView: some View {
        HStack(spacing: 12) {
            Button(action: toggleListening) {
                Image(systemName: isListening ? "waveform.circle.fill" : "mic.circle")
                    .font(.system(size: 32))
                    .foregroundColor(isListening ? .red : .cyan)
            }

            TextField("Ask JARVIS...", text: $userInput)
                .textFieldStyle(PlainTextFieldStyle())
                .font(.system(size: 16, design: .monospaced))
                .foregroundColor(.white)
                .padding(12)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(Color.cyan.opacity(0.5), lineWidth: 1)
                        .background(
                            RoundedRectangle(cornerRadius: 8)
                                .fill(Color.black.opacity(0.3))
                        )
                )
                .onSubmit {
                    sendMessage()
                }

            Button(action: sendMessage) {
                Image(systemName: "arrow.up.circle.fill")
                    .font(.system(size: 32))
                    .foregroundColor(.cyan)
            }
            .disabled(userInput.isEmpty)
        }
        .padding()
        .background(Color.black.opacity(0.5))
    }

    // MARK: - Settings Sheet
    private var settingsSheet: some View {
        NavigationView {
            Form {
                Section("Bridge Server") {
                    TextField("Host", text: $bridgeHost)
                    TextField("Port", text: $bridgePort)
                        .keyboardType(.numberPad)

                    Button("Reconnect") {
                        bridge.disconnect()
                        connectBridge()
                        showSettings = false
                    }
                }

                Section("Status") {
                    HStack {
                        Text("Connected")
                        Spacer()
                        Text(bridge.isConnected ? "Yes" : "No")
                            .foregroundColor(bridge.isConnected ? .green : .red)
                    }
                    HStack {
                        Text("State")
                        Spacer()
                        Text(bridge.currentState)
                    }
                }
            }
            .navigationTitle("JARVIS Settings")
            .navigationBarItems(trailing: Button("Done") { showSettings = false })
        }
    }

    // MARK: - Actions

    private func connectBridge() {
        bridge.configure(host: bridgeHost, port: Int(bridgePort) ?? 8765)
        bridge.connect()
    }

    private func greetOwner() {
        let greeting = "Good \(timeOfDayGreeting()), Guy. JARVIS online and ready. How may I assist you?"
        addJARVISResponse(greeting)
        speakResponse(greeting)
    }

    private func timeOfDayGreeting() -> String {
        let hour = Calendar.current.component(.hour, from: Date())
        switch hour {
        case 5..<12: return "morning"
        case 12..<17: return "afternoon"
        case 17..<21: return "evening"
        default: return "evening"
        }
    }

    private func sendMessage() {
        guard !userInput.isEmpty else { return }

        let message = userInput
        userInput = ""

        conversationHistory.append(ConversationMessage(text: message, isUser: true))

        // Set thinking emotion
        Task {
            await bridge.setEmotion("thinking")
        }

        // Simulate AI response
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
            let response = generateResponse(to: message)
            addJARVISResponse(response)
            speakResponse(response)
        }
    }

    private func addJARVISResponse(_ text: String) {
        conversationHistory.append(ConversationMessage(text: text, isUser: false))
    }

    private func speakResponse(_ text: String) {
        // Send to bridge for Unity lip sync
        Task {
            await bridge.speak(text)
        }

        // Also use local TTS
        speechSynthesizer.speak(text)
    }

    private func generateResponse(to input: String) -> String {
        let lowercased = input.lowercased()

        if lowercased.contains("drug") || lowercased.contains("medication") || lowercased.contains("interaction") {
            return "I can help you check drug interactions. Please specify the medications you'd like me to analyze, and I'll cross-reference our database of over 133,000 known interactions."
        } else if lowercased.contains("hello") || lowercased.contains("hi") {
            return "Hello, Guy. All systems are operational. Is there anything specific you'd like me to assist with?"
        } else if lowercased.contains("status") {
            return "Current status: All core systems online. Unity avatar \(bridge.isConnected ? "connected" : "disconnected"). Drug interaction database loaded."
        } else {
            return "Understood, Guy. I'm processing your request."
        }
    }

    // MARK: - Speech Recognition

    private func requestSpeechAuthorization() {
        SFSpeechRecognizer.requestAuthorization { _ in }
    }

    private func toggleListening() {
        if isListening {
            stopListening()
        } else {
            startListening()
        }
    }

    private func startListening() {
        guard let recognizer = speechRecognizer, recognizer.isAvailable else { return }

        isListening = true

        Task {
            await bridge.setState("listening")
        }

        recognitionRequest = SFSpeechAudioBufferRecognitionRequest()

        let inputNode = audioEngine.inputNode
        let recordingFormat = inputNode.outputFormat(forBus: 0)

        inputNode.installTap(onBus: 0, bufferSize: 1024, format: recordingFormat) { buffer, _ in
            self.recognitionRequest?.append(buffer)
        }

        audioEngine.prepare()

        do {
            try audioEngine.start()
        } catch {
            return
        }

        recognitionTask = recognizer.recognitionTask(with: recognitionRequest!) { result, error in
            if let result = result {
                self.userInput = result.bestTranscription.formattedString
            }

            if error != nil || (result?.isFinal ?? false) {
                self.stopListening()
                if !self.userInput.isEmpty {
                    self.sendMessage()
                }
            }
        }
    }

    private func stopListening() {
        audioEngine.stop()
        audioEngine.inputNode.removeTap(onBus: 0)
        recognitionRequest?.endAudio()
        recognitionTask?.cancel()

        isListening = false

        Task {
            await bridge.setState("idle")
        }
    }
}

// MARK: - Speech Synthesizer
@MainActor
class JARVISSpeechSynthesizer: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    private let synthesizer = AVSpeechSynthesizer()

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func speak(_ text: String) {
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = AVSpeechSynthesisVoice(language: "en-GB")
        utterance.rate = 0.5
        utterance.pitchMultiplier = 0.9

        synthesizer.speak(utterance)
    }
}

// MARK: - Conversation Message
struct ConversationMessage: Identifiable {
    let id = UUID()
    let text: String
    let isUser: Bool
    let timestamp = Date()
}

// MARK: - Conversation Bubble
struct ConversationBubble: View {
    let message: ConversationMessage

    var body: some View {
        HStack {
            if message.isUser { Spacer() }

            VStack(alignment: message.isUser ? .trailing : .leading, spacing: 4) {
                Text(message.text)
                    .font(.system(size: 14, design: .monospaced))
                    .foregroundColor(message.isUser ? .white : .cyan)
                    .padding(12)
                    .background(
                        RoundedRectangle(cornerRadius: 12)
                            .fill(message.isUser ? Color.blue.opacity(0.3) : Color.cyan.opacity(0.1))
                            .overlay(
                                RoundedRectangle(cornerRadius: 12)
                                    .stroke(message.isUser ? Color.blue.opacity(0.5) : Color.cyan.opacity(0.3), lineWidth: 1)
                            )
                    )

                Text(formatTime(message.timestamp))
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundColor(.gray)
            }

            if !message.isUser { Spacer() }
        }
    }

    private func formatTime(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.timeStyle = .short
        return formatter.string(from: date)
    }
}

// MARK: - Button Style
struct JARVISButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .medium, design: .monospaced))
            .foregroundColor(.cyan)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(
                RoundedRectangle(cornerRadius: 4)
                    .stroke(Color.cyan.opacity(0.5), lineWidth: 1)
                    .background(
                        RoundedRectangle(cornerRadius: 4)
                            .fill(Color.cyan.opacity(configuration.isPressed ? 0.2 : 0.1))
                    )
            )
            .scaleEffect(configuration.isPressed ? 0.95 : 1)
    }
}

// MARK: - Preview
struct JARVISOwnerView_Previews: PreviewProvider {
    static var previews: some View {
        JARVISOwnerView()
    }
}
