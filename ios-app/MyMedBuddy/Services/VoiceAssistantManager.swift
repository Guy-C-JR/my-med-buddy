/*
 Voice Assistant Manager
 Handles wake word detection, speech recognition, and AI interaction.
*/

import Foundation
import Speech
import AVFoundation
import Combine
import AudioToolbox

// MARK: - Voice Assistant Manager

@MainActor
class VoiceAssistantManager: ObservableObject {
    // MARK: - Published Properties

    @Published var isListening = false
    @Published var isProcessing = false
    @Published var statusMessage = "Say 'Hey Med Buddy' to start"
    @Published var lastResponse: String?
    @Published var lastResponseBlockedByEvidenceGuard = false
    @Published var lastSafetyMetadata: AssistantResponse.SafetyMetadata?
    @Published var lastClarificationContract: AssistantResponse.ClarificationContract?
    @Published var lastAssistantState: AssistantState = .idle
    @Published var transcribedText = ""
    @Published var errorMessage: String?
    @Published var transcriptionProvider: SpeechProvider = .aiToolkit
    @Published var synthesisProvider: SpeechProvider = .aiToolkit

    // MARK: - Private Properties

    private var speechRecognizer: SFSpeechRecognizer?
    private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    private var recognitionTask: SFSpeechRecognitionTask?
    private var audioEngine = AVAudioEngine()

    private var wakeWords: [String] = ["hey med buddy", "hey buddy"]
    @Published private(set) var isWakeWordActive = false
    private var commandTimeout: DispatchWorkItem?

    private let apiService: APIService
    private let synthesizer = AVSpeechSynthesizer()
    private var audioPlayer: AVAudioPlayer?
    private var lastSubmittedPrompt: String?

    private var cancellables = Set<AnyCancellable>()

    // Selected voice profile
    @Published var selectedVoiceProfile: VoiceProfile = VoiceAssistantManager.defaultLaunchVoiceProfile

    var effectiveVoiceProfile: VoiceProfile {
        shouldForceDeveloperEveVoice ? .eve : selectedVoiceProfile
    }

    var displayedVoiceProfileName: String {
        effectiveVoiceProfile.displayName
    }

    var isAwaitingClarification: Bool {
        lastClarificationContract?.needsClarification == true
    }

    var isDeveloperVoiceLocked: Bool {
        shouldForceDeveloperEveVoice
    }

    // MARK: - Voice Profiles

    enum AssistantState: String {
        case idle
        case processing
        case answer
        case refusal
        case clarification
        case blocked
        case error
    }

    enum SpeechProvider: String, CaseIterable, Identifiable {
        case aiToolkit = "AI Toolkit"
        case appleOnDevice = "Apple On-Device"

        var id: String { rawValue }

        var displayName: String { rawValue }

        // Backend speech provider slug (nil means "use backend default").
        var backendSpeechProvider: String? {
            switch self {
            case .aiToolkit:
                return nil
            case .appleOnDevice:
                return "null"
            }
        }
    }

    enum VoiceGender: String, CaseIterable, Identifiable {
        case male = "Male"
        case female = "Female"
        case classic = "Classic"

        var id: String { rawValue }
    }

    enum VoiceProfile: String, CaseIterable, Identifiable {
        case eve
        case atlas
        case nolan
        case reid
        case victor
        case miles
        case aria
        case claire
        case selene
        case naomi
        case vera
        case microsoftSam

        var id: String { rawValue }

        var displayName: String {
            switch self {
            case .eve: return "Eve"
            case .atlas: return "Atlas"
            case .nolan: return "Nolan"
            case .reid: return "Reid"
            case .victor: return "Victor"
            case .miles: return "Miles"
            case .aria: return "Aria"
            case .claire: return "Claire"
            case .selene: return "Selene"
            case .naomi: return "Naomi"
            case .vera: return "Vera"
            case .microsoftSam: return "Microsoft Sam"
            }
        }

        var gender: VoiceGender {
            switch self {
            case .atlas, .nolan, .reid, .victor, .miles:
                return .male
            case .eve, .aria, .claire, .selene, .naomi, .vera:
                return .female
            case .microsoftSam:
                return .classic
            }
        }

        var aiToolkitVoiceID: String {
            switch self {
            case .eve: return "eve_primary_v1"
            case .atlas: return "male_atlas_v1"
            case .nolan: return "male_nolan_v1"
            case .reid: return "male_reid_v1"
            case .victor: return "male_victor_v1"
            case .miles: return "male_miles_v1"
            case .aria: return "female_aria_v1"
            case .claire: return "female_claire_v1"
            case .selene: return "female_selene_v1"
            case .naomi: return "female_naomi_v1"
            case .vera: return "female_vera_v1"
            case .microsoftSam: return "classic_microsoft_sam_v1"
            }
        }

        // Profile token sent to backend assistant endpoints.
        var backendVoiceProfile: String {
            switch self {
            case .eve:
                return "eve"
            default:
                return rawValue
            }
        }

        var appleVoiceNameHints: [String] {
            switch self {
            case .eve:
                return ["Samantha", "Ava", "Karen"]
            case .atlas, .nolan, .reid, .victor:
                return ["Daniel", "Alex", "Tom"]
            case .miles:
                return ["Alex", "Daniel", "Fred"]
            case .aria, .claire:
                return ["Samantha", "Ava", "Karen"]
            case .selene:
                return ["Moira", "Samantha", "Tessa"]
            case .naomi:
                return ["Karen", "Samantha", "Tessa"]
            case .vera:
                return ["Tessa", "Samantha", "Moira"]
            case .microsoftSam:
                return ["Fred", "Ralph", "Daniel"]
            }
        }

        static var maleVoices: [VoiceProfile] {
            allCases.filter { $0.gender == .male }
        }

        static var femaleVoices: [VoiceProfile] {
            allCases.filter { $0.gender == .female }
        }

        static var classicVoices: [VoiceProfile] {
            allCases.filter { $0.gender == .classic }
        }
    }

    private static var defaultLaunchVoiceProfile: VoiceProfile {
        if let raw = ProcessInfo.processInfo.environment["MEDBUDDY_FORCE_EVE_VOICE"]?.lowercased() {
            return ["1", "true", "yes", "on"].contains(raw) ? .eve : .atlas
        }
        #if targetEnvironment(simulator)
        return .eve
        #else
        return .atlas
        #endif
    }

    // MARK: - Initialization

    init(apiService: APIService = APIService.shared) {
        self.apiService = apiService
        loadVoicePreferences()
        bindPreferences()
        setupSpeechRecognition()
    }

    private enum PreferenceKey {
        static let selectedVoiceProfile = "voice.selectedProfile"
        static let transcriptionProvider = "voice.transcriptionProvider"
        static let synthesisProvider = "voice.synthesisProvider"
    }

    private func loadVoicePreferences() {
        let defaults = UserDefaults.standard
        if let storedProfile = defaults.string(forKey: PreferenceKey.selectedVoiceProfile),
           let profile = VoiceProfile(rawValue: storedProfile) {
            selectedVoiceProfile = profile
        }
        if let storedTranscription = defaults.string(forKey: PreferenceKey.transcriptionProvider),
           let provider = SpeechProvider(rawValue: storedTranscription) {
            transcriptionProvider = provider
        }
        if let storedSynthesis = defaults.string(forKey: PreferenceKey.synthesisProvider),
           let provider = SpeechProvider(rawValue: storedSynthesis) {
            synthesisProvider = provider
        }
        applyDeveloperVoiceOverrideIfNeeded()
    }

    private var shouldForceDeveloperEveVoice: Bool {
        if let raw = ProcessInfo.processInfo.environment["MEDBUDDY_FORCE_EVE_VOICE"]?.lowercased() {
            return ["1", "true", "yes", "on"].contains(raw)
        }
        #if targetEnvironment(simulator)
        return true
        #else
        return false
        #endif
    }

    private func bindPreferences() {
        $selectedVoiceProfile
            .sink { [weak self] profile in
                guard let self else { return }
                if self.shouldForceDeveloperEveVoice && profile != .eve {
                    if self.selectedVoiceProfile != .eve {
                        self.selectedVoiceProfile = .eve
                    }
                    return
                }
                UserDefaults.standard.set(self.effectiveVoiceProfile.rawValue, forKey: PreferenceKey.selectedVoiceProfile)
            }
            .store(in: &cancellables)

        $transcriptionProvider
            .sink { provider in
                UserDefaults.standard.set(provider.rawValue, forKey: PreferenceKey.transcriptionProvider)
            }
            .store(in: &cancellables)

        $synthesisProvider
            .sink { [weak self] provider in
                guard let self else { return }
                if self.shouldForceDeveloperEveVoice && provider != .aiToolkit {
                    if self.synthesisProvider != .aiToolkit {
                        self.synthesisProvider = .aiToolkit
                    }
                    return
                }
                UserDefaults.standard.set(provider.rawValue, forKey: PreferenceKey.synthesisProvider)
            }
            .store(in: &cancellables)
    }

    func applyDeveloperVoiceOverrideIfNeeded() {
        guard shouldForceDeveloperEveVoice else { return }
        let defaults = UserDefaults.standard
        if selectedVoiceProfile != .eve {
            selectedVoiceProfile = .eve
        }
        if synthesisProvider != .aiToolkit {
            synthesisProvider = .aiToolkit
        }
        defaults.set(VoiceProfile.eve.rawValue, forKey: PreferenceKey.selectedVoiceProfile)
        defaults.set(SpeechProvider.aiToolkit.rawValue, forKey: PreferenceKey.synthesisProvider)
    }

    private var effectiveSynthesisProvider: SpeechProvider {
        shouldForceDeveloperEveVoice ? .aiToolkit : synthesisProvider
    }

    // MARK: - Setup

    private func setupSpeechRecognition() {
        // Request authorization
        SFSpeechRecognizer.requestAuthorization { [weak self] status in
            DispatchQueue.main.async {
                switch status {
                case .authorized:
                    self?.speechRecognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
                    self?.statusMessage = "Say 'Hey Med Buddy' to start"
                case .denied:
                    self?.errorMessage = "Speech recognition access denied"
                case .restricted:
                    self?.errorMessage = "Speech recognition is restricted"
                case .notDetermined:
                    self?.errorMessage = "Speech recognition not authorized"
                @unknown default:
                    break
                }
            }
        }
    }

    // MARK: - Public Methods

    func registerWakeWords(_ words: [String]) {
        wakeWords = words.map { $0.lowercased() }
    }

    func startListening() {
        guard !isListening else { return }
        guard speechRecognizer?.isAvailable == true else {
            // Simulator and some devices may not expose live speech capture.
            // Keep this non-fatal so the dashboard does not show a major error card.
            errorMessage = nil
            statusMessage = "Voice capture unavailable here. Use Ask My Med Buddy text input."
            return
        }

        do {
            try startAudioEngine()
            isListening = true
            isWakeWordActive = false
            statusMessage = "Listening for 'Hey Med Buddy'..."
        } catch {
            errorMessage = "Failed to start audio engine: \(error.localizedDescription)"
        }
    }

    func pauseListening() {
        stopAudioEngine()
        isListening = false
        statusMessage = "Paused"
    }

    func stopListening() {
        stopAudioEngine()
        isListening = false
        isWakeWordActive = false
        statusMessage = "Stopped"
    }

    func askAssistant(_ prompt: String) async {
        let trimmedPrompt = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedPrompt.isEmpty else { return }
        applyDeveloperVoiceOverrideIfNeeded()
        let pendingClarification = lastClarificationContract
        let pendingOriginalPrompt = lastSubmittedPrompt

        beginAssistantRequest(status: "Processing...")

        do {
            let resolvedPrompt = try await resolveCommandText(trimmedPrompt)
            let clarificationContext = clarificationFollowupContext(
                for: resolvedPrompt,
                clarification: pendingClarification,
                originalPrompt: pendingOriginalPrompt
            )
            let promptForBackend = clarificationContext.isEmpty
                ? resolvedPrompt
                : buildClarificationContinuationPrompt(details: resolvedPrompt, originalPrompt: pendingOriginalPrompt)
            if clarificationContext.isEmpty {
                lastSubmittedPrompt = resolvedPrompt
            }
            let response = try await apiService.queryAssistant(
                query: promptForBackend,
                voiceProfile: effectiveVoiceProfile,
                provider: effectiveSynthesisProvider.backendSpeechProvider,
                context: clarificationContext
            )

            finishAssistantRequest(
                text: response.text,
                safety: response.safety,
                clarification: response.clarification,
                status: "Response ready"
            )
            speak(response.text)
        } catch {
            errorMessage = error.localizedDescription
            statusMessage = "Error occurred"
            isProcessing = false
            lastAssistantState = .error
        }
    }

    func askAssistantWithRecordedAudio(
        _ audioData: Data,
        mimeType: String = "audio/m4a",
        additionalContext: [String: Any] = [:]
    ) async {
        guard !audioData.isEmpty else { return }
        applyDeveloperVoiceOverrideIfNeeded()

        beginAssistantRequest(status: "Processing voice message...")

        do {
            var context: [String: Any] = additionalContext
            context["voice_profile"] = effectiveVoiceProfile.backendVoiceProfile

            let response = try await apiService.queryAssistantVoice(
                audioData: audioData,
                mimeType: mimeType,
                voiceProfile: effectiveVoiceProfile.backendVoiceProfile,
                speechProvider: effectiveSynthesisProvider.backendSpeechProvider,
                context: context
            )

            finishAssistantRequest(
                text: response.text,
                safety: response.safety,
                clarification: response.clarification,
                status: "Voice response ready"
            )

            if let audioBase64 = response.audioBase64,
               let data = Data(base64Encoded: audioBase64) {
                try? playSynthesizedAudio(data)
                return
            }

            if let audioURLString = response.audioURL,
               let audioURL = URL(string: audioURLString) {
                let resolvedURL: URL
                if audioURL.scheme == nil {
                    resolvedURL = apiService.baseURL.appendingPathComponent(audioURLString.trimmingCharacters(in: CharacterSet(charactersIn: "/")))
                } else {
                    resolvedURL = audioURL
                }
                let (data, _) = try await URLSession.shared.data(from: resolvedURL)
                try? playSynthesizedAudio(data)
                return
            }

            speak(response.text)
        } catch {
            errorMessage = error.localizedDescription
            statusMessage = "Error occurred"
            isProcessing = false
            lastAssistantState = .error
        }
    }

    // MARK: - Audio Engine

    private func startAudioEngine() throws {
        // Cancel any previous task
        recognitionTask?.cancel()
        recognitionTask = nil

        // Configure audio session
        let audioSession = AVAudioSession.sharedInstance()
        try audioSession.setCategory(.record, mode: .measurement, options: .duckOthers)
        try audioSession.setActive(true, options: .notifyOthersOnDeactivation)

        // Create recognition request
        recognitionRequest = SFSpeechAudioBufferRecognitionRequest()
        guard let recognitionRequest = recognitionRequest else {
            throw VoiceError.recognitionRequestFailed
        }

        recognitionRequest.shouldReportPartialResults = true
        recognitionRequest.requiresOnDeviceRecognition = false

        // Get input node
        let inputNode = audioEngine.inputNode
        let recordingFormat = inputNode.outputFormat(forBus: 0)

        // Install tap
        inputNode.installTap(onBus: 0, bufferSize: 1024, format: recordingFormat) { [weak self] buffer, _ in
            self?.recognitionRequest?.append(buffer)
        }

        // Start audio engine
        audioEngine.prepare()
        try audioEngine.start()

        // Start recognition
        recognitionTask = speechRecognizer?.recognitionTask(with: recognitionRequest) { [weak self] result, error in
            self?.handleRecognitionResult(result, error: error)
        }
    }

    private func stopAudioEngine() {
        audioEngine.stop()
        audioEngine.inputNode.removeTap(onBus: 0)
        recognitionRequest?.endAudio()
        recognitionTask?.cancel()
        recognitionTask = nil
        recognitionRequest = nil
    }

    // MARK: - Recognition Handling

    private func handleRecognitionResult(_ result: SFSpeechRecognitionResult?, error: Error?) {
        guard let result = result else {
            if let error = error {
                DispatchQueue.main.async {
                    self.errorMessage = error.localizedDescription
                }
            }
            return
        }

        let transcription = result.bestTranscription.formattedString.lowercased()
        DispatchQueue.main.async {
            self.transcribedText = transcription
        }

        // Check for wake word
        if !isWakeWordActive {
            for wakeWord in wakeWords {
                if transcription.contains(wakeWord) {
                    activateWakeWord()
                    break
                }
            }
        } else {
            // Process command
            handleCommand(transcription)
        }
    }

    private func activateWakeWord() {
        isWakeWordActive = true
        statusMessage = "Listening... Ask your question"

        // Play activation sound
        playActivationSound()

        // Set timeout for command
        commandTimeout?.cancel()
        commandTimeout = DispatchWorkItem { [weak self] in
            self?.deactivateWakeWord()
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 10, execute: commandTimeout!)
    }

    private func deactivateWakeWord() {
        isWakeWordActive = false
        statusMessage = "Say 'Hey Med Buddy' to start"
        transcribedText = ""
    }

    // MARK: - Command Processing

    private func handleCommand(_ text: String) {
        // Remove wake word from text
        var command = text
        for wakeWord in wakeWords {
            command = command.replacingOccurrences(of: wakeWord, with: "")
        }
        command = command.trimmingCharacters(in: .whitespaces)

        guard !command.isEmpty else { return }

        // Check if this looks like a complete question/command
        let isComplete = command.contains("?") ||
                         command.hasSuffix(".") ||
                         command.split(separator: " ").count >= 3

        if isComplete {
            processCommand(command)
        }
    }

    private func processCommand(_ command: String) {
        commandTimeout?.cancel()
        applyDeveloperVoiceOverrideIfNeeded()
        let pendingClarification = self.lastClarificationContract
        let pendingOriginalPrompt = self.lastSubmittedPrompt
        beginAssistantRequest(status: "Processing...")

        Task {
            do {
                let resolvedCommand = try await resolveCommandText(command)
                let clarificationContext = self.clarificationFollowupContext(
                    for: resolvedCommand,
                    clarification: pendingClarification,
                    originalPrompt: pendingOriginalPrompt
                )
                let promptForBackend = clarificationContext.isEmpty
                    ? resolvedCommand
                    : self.buildClarificationContinuationPrompt(details: resolvedCommand, originalPrompt: pendingOriginalPrompt)
                if clarificationContext.isEmpty {
                    self.lastSubmittedPrompt = resolvedCommand
                }
                let response = try await apiService.queryAssistant(
                    query: promptForBackend,
                    voiceProfile: effectiveVoiceProfile,
                    provider: effectiveSynthesisProvider.backendSpeechProvider,
                    context: clarificationContext
                )

                await MainActor.run {
                    self.finishAssistantRequest(
                        text: response.text,
                        safety: response.safety,
                        clarification: response.clarification,
                        status: "Response ready"
                    )

                    // Speak the response
                    self.speak(response.text)
                }
            } catch {
                await MainActor.run {
                    self.errorMessage = error.localizedDescription
                    self.isProcessing = false
                    self.statusMessage = "Error occurred"
                    self.lastAssistantState = .error
                }
            }
        }

        // Reset for next command
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            self.deactivateWakeWord()
        }
    }

    func submitClarificationSelection(
        _ option: AssistantResponse.ClarificationOption,
        medicationName: String?
    ) async {
        applyDeveloperVoiceOverrideIfNeeded()
        let optionValue = option.value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !optionValue.isEmpty else { return }

        let normalizedMedication = medicationName?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let hasMedication = !(normalizedMedication ?? "").isEmpty
        let originalPrompt = lastSubmittedPrompt ?? "interaction safety question"
        let targetField = lastClarificationContract?.targetField ?? "medication_class"

        var clarificationContext: [String: Any] = [
            "selected_option": optionValue,
            "selected_label": option.label,
            "target_field": targetField,
            "original_query": originalPrompt,
        ]
        if let normalizedMedication, !normalizedMedication.isEmpty {
            clarificationContext["optional_medication_name"] = normalizedMedication
        }

        var context: [String: Any] = [
            "clarification": clarificationContext,
            "original_query": originalPrompt,
        ]
        let medicationCandidates = collectMedicationCandidates(
            originalPrompt: originalPrompt,
            selectedOption: optionValue,
            medicationName: normalizedMedication,
            freeTextDetails: nil
        )
        if !medicationCandidates.isEmpty {
            context["medications"] = medicationCandidates
        }

        var followupPrompt = """
        Clarification for the prior medication safety question.
        Original question: \(originalPrompt)
        Selected \(targetField): \(optionValue) (\(option.label)).
        """
        if hasMedication, let normalizedMedication {
            followupPrompt += "\nOptional medication name provided: \(normalizedMedication)."
        }
        followupPrompt += "\nPlease continue the interaction safety assessment."

        beginAssistantRequest(status: "Applying clarification...")

        do {
            let response = try await apiService.queryAssistant(
                query: followupPrompt,
                voiceProfile: effectiveVoiceProfile,
                provider: effectiveSynthesisProvider.backendSpeechProvider,
                context: context
            )

            finishAssistantRequest(
                text: response.text,
                safety: response.safety,
                clarification: response.clarification,
                status: "Response ready"
            )
            speak(response.text)
        } catch {
            errorMessage = error.localizedDescription
            statusMessage = "Error occurred"
            isProcessing = false
            lastAssistantState = .error
        }
    }

    func submitClarificationDetails(_ details: String) async {
        let trimmedDetails = details.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedDetails.isEmpty else { return }
        guard isAwaitingClarification else {
            await askAssistant(trimmedDetails)
            return
        }

        applyDeveloperVoiceOverrideIfNeeded()
        let pendingClarification = lastClarificationContract
        let pendingOriginalPrompt = lastSubmittedPrompt

        beginAssistantRequest(status: "Applying clarification...")

        do {
            let resolvedDetails = try await resolveCommandText(trimmedDetails)
            let clarificationContext = clarificationFollowupContext(
                for: resolvedDetails,
                clarification: pendingClarification,
                originalPrompt: pendingOriginalPrompt
            )
            let promptForBackend = buildClarificationContinuationPrompt(
                details: resolvedDetails,
                originalPrompt: pendingOriginalPrompt
            )

            let response = try await apiService.queryAssistant(
                query: promptForBackend,
                voiceProfile: effectiveVoiceProfile,
                provider: effectiveSynthesisProvider.backendSpeechProvider,
                context: clarificationContext
            )

            finishAssistantRequest(
                text: response.text,
                safety: response.safety,
                clarification: response.clarification,
                status: "Response ready"
            )
            speak(response.text)
        } catch {
            errorMessage = error.localizedDescription
            statusMessage = "Error occurred"
            isProcessing = false
            lastAssistantState = .error
        }
    }

    private func clarificationFollowupContext(
        for details: String,
        clarification: AssistantResponse.ClarificationContract?,
        originalPrompt: String?
    ) -> [String: Any] {
        guard
            let clarification,
            clarification.needsClarification == true
        else {
            return [:]
        }

        let originalPrompt = (originalPrompt ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !originalPrompt.isEmpty else {
            return [:]
        }

        let targetField = clarification.targetField ?? "medication_name"
        let medicationCandidates = collectMedicationCandidates(
            originalPrompt: originalPrompt,
            selectedOption: nil,
            medicationName: nil,
            freeTextDetails: details
        )

        var clarificationContext: [String: Any] = [
            "selected_option": "free_text_followup",
            "selected_label": "Free text follow-up",
            "target_field": targetField,
            "optional_medication_name": details,
            "original_query": originalPrompt,
        ]
        if let expectedContextKey = clarification.expectedContextKey, !expectedContextKey.isEmpty {
            clarificationContext["expected_context_key"] = expectedContextKey
        }

        var context: [String: Any] = [
            "clarification": clarificationContext,
            "original_query": originalPrompt,
        ]
        if !medicationCandidates.isEmpty {
            context["medications"] = medicationCandidates
        }
        return context
    }

    private func buildClarificationContinuationPrompt(details: String, originalPrompt: String?) -> String {
        let sourcePrompt = originalPrompt ?? "interaction safety question"
        return """
        Clarification for the prior medication safety question.
        Original question: \(sourcePrompt)
        Additional details: \(details)
        Please continue the interaction safety assessment.
        """
    }

    private func collectMedicationCandidates(
        originalPrompt: String,
        selectedOption: String?,
        medicationName: String?,
        freeTextDetails: String?
    ) -> [String] {
        var candidates: [String] = []

        if let option = selectedOption?.trimmingCharacters(in: .whitespacesAndNewlines),
           !option.isEmpty {
            appendUniqueMedication(option, into: &candidates)
        }

        if let medicationName {
            let trimmed = medicationName.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                appendUniqueMedication(trimmed, into: &candidates)
                if let candidate = extractMedicationCandidate(from: trimmed) {
                    appendUniqueMedication(candidate, into: &candidates)
                }
            }
        }

        if let freeTextDetails, let candidate = extractMedicationCandidate(from: freeTextDetails) {
            appendUniqueMedication(candidate, into: &candidates)
        }

        for inferred in inferredMedicationHints(from: originalPrompt) {
            appendUniqueMedication(inferred, into: &candidates)
        }
        return candidates
    }

    private func inferredMedicationHints(from text: String) -> [String] {
        let lowered = text.lowercased()
        var hints: [String] = []
        if lowered.contains("alcohol")
            || lowered.contains("ethanol")
            || lowered.contains("wine")
            || lowered.contains("beer")
            || lowered.contains("liquor")
            || lowered.contains("drinks") {
            hints.append("ethanol")
        }
        return hints
    }

    private func extractMedicationCandidate(from text: String) -> String? {
        let lowered = text.lowercased()
        let classHints: [String: String] = [
            "statin": "statin_class",
            "beta blocker": "beta_blocker_class",
            "ace inhibitor": "ace_inhibitor_class",
            "arb": "arb_class",
            "calcium channel blocker": "calcium_channel_blocker_class",
        ]
        for (hint, canonical) in classHints where lowered.contains(hint) {
            return canonical
        }

        let tokens = lowered
            .components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { !$0.isEmpty }
        let stopWords: Set<String> = [
            "i", "im", "i'm", "am", "taking", "take", "on", "in", "the", "a", "an", "my",
            "med", "meds", "medication", "morning", "night", "evening", "daily", "at",
            "with", "for", "to", "and", "of", "is", "it", "this", "that", "mg", "mcg",
            "ml", "tablet", "capsule", "pill",
        ]

        for token in tokens {
            if stopWords.contains(token) {
                continue
            }
            if token.contains(where: { $0.isNumber }) {
                continue
            }
            if token.allSatisfy({ $0.isNumber }) {
                continue
            }
            if token.count < 4 {
                continue
            }
            return token
        }
        return nil
    }

    private func appendUniqueMedication(_ value: String, into list: inout [String]) {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let key = trimmed.lowercased()
        if !list.map({ $0.lowercased() }).contains(key) {
            list.append(trimmed)
        }
    }

    // MARK: - Text-to-Speech

    private func speak(_ text: String) {
        applyDeveloperVoiceOverrideIfNeeded()
        if effectiveSynthesisProvider == .aiToolkit {
            Task {
                await speakWithAIToolkit(text)
            }
            return
        }
        speakLocally(text)
    }

    private func speakLocally(_ text: String) {
        let utterance = AVSpeechUtterance(string: text)
        let activeVoiceProfile = effectiveVoiceProfile

        // Configure voice based on selected profile
        if let voice = preferredAppleVoice(for: activeVoiceProfile) {
            utterance.voice = voice
        } else {
            utterance.voice = AVSpeechSynthesisVoice(language: "en-US")
        }

        if activeVoiceProfile == .microsoftSam {
            utterance.rate = 0.44
            utterance.pitchMultiplier = 0.82
        } else {
            utterance.rate = 0.52
            utterance.pitchMultiplier = 1.0
        }
        utterance.volume = 1.0

        // Stop any ongoing speech
        audioPlayer?.stop()
        if synthesizer.isSpeaking {
            synthesizer.stopSpeaking(at: .immediate)
        }

        synthesizer.speak(utterance)
    }

    private func preferredAppleVoice(for profile: VoiceProfile) -> AVSpeechSynthesisVoice? {
        let voices = AVSpeechSynthesisVoice.speechVoices().filter { $0.language.hasPrefix("en") }
        for hint in profile.appleVoiceNameHints {
            if let matched = voices.first(where: { $0.name.lowercased().contains(hint.lowercased()) }) {
                return matched
            }
        }
        return AVSpeechSynthesisVoice(language: "en-US")
    }

    private func resolveCommandText(_ command: String) async throws -> String {
        guard transcriptionProvider == .aiToolkit else {
            return command
        }

        do {
            let refined = try await apiService.refineTranscriptWithAIToolkit(transcript: command)
            return refined.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? command : refined
        } catch {
            return command
        }
    }

    private func speakWithAIToolkit(_ text: String) async {
        do {
            let synthesis = try await apiService.synthesizeSpeechWithAIToolkit(text: text, voiceProfile: effectiveVoiceProfile)

            if let audioBase64 = synthesis.audioBase64,
               let audioData = Data(base64Encoded: audioBase64) {
                try playSynthesizedAudio(audioData)
                return
            }

            if let audioURLString = synthesis.audioURL {
                let resolvedURL: URL
                if let parsed = URL(string: audioURLString), parsed.scheme != nil {
                    resolvedURL = parsed
                } else {
                    resolvedURL = apiService.baseURL.appendingPathComponent(
                        audioURLString.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
                    )
                }
                let (audioData, _) = try await URLSession.shared.data(from: resolvedURL)
                try playSynthesizedAudio(audioData)
                return
            }

            if shouldForceDeveloperEveVoice {
                await MainActor.run {
                    let providerName = synthesis.provider ?? "backend TTS"
                    let voiceName = synthesis.voice ?? effectiveVoiceProfile.displayName
                    self.statusMessage = "\(voiceName) voice unavailable from \(providerName)."
                    self.errorMessage = "Developer Eve voice did not return playable audio. Check ElevenLabs key/voice mapping."
                }
                return
            }

            await MainActor.run {
                self.statusMessage = "Cloud voice unavailable, using local voice"
                self.errorMessage = nil
                self.speakLocally(text)
            }
        } catch {
            if shouldForceDeveloperEveVoice {
                await MainActor.run {
                    self.statusMessage = "Eve cloud voice unavailable."
                    self.errorMessage = "Developer Eve voice failed: \(error.localizedDescription)"
                }
                return
            }
            await MainActor.run {
                self.statusMessage = "Cloud voice unavailable, using local voice"
                self.errorMessage = nil
                self.speakLocally(text)
            }
        }
    }

    private func playSynthesizedAudio(_ audioData: Data) throws {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
        try session.setActive(true, options: .notifyOthersOnDeactivation)

        if synthesizer.isSpeaking {
            synthesizer.stopSpeaking(at: .immediate)
        }

        audioPlayer = try AVAudioPlayer(data: audioData)
        audioPlayer?.prepareToPlay()
        audioPlayer?.play()
    }

    private func playActivationSound() {
        AudioServicesPlaySystemSound(1057) // System sound for activation
    }

    private func beginAssistantRequest(status: String) {
        isProcessing = true
        statusMessage = status
        errorMessage = nil
        lastResponseBlockedByEvidenceGuard = false
        lastSafetyMetadata = nil
        lastClarificationContract = nil
        lastAssistantState = .processing
    }

    private func finishAssistantRequest(
        text: String,
        safety: AssistantResponse.SafetyMetadata?,
        clarification: AssistantResponse.ClarificationContract?,
        status: String
    ) {
        lastResponse = text
        lastSafetyMetadata = safety
        lastClarificationContract = clarification
        lastResponseBlockedByEvidenceGuard = safety?.blocked == true
        statusMessage = status
        isProcessing = false
        lastAssistantState = classifyAssistantState(text: text, safety: safety, clarification: clarification)
    }

    private func classifyAssistantState(
        text: String,
        safety: AssistantResponse.SafetyMetadata?,
        clarification: AssistantResponse.ClarificationContract?
    ) -> AssistantState {
        if safety?.blocked == true {
            return .blocked
        }
        if clarification?.needsClarification == true {
            return .clarification
        }
        let normalized = text.lowercased()
        if isClarificationResponse(normalized) {
            return .clarification
        }
        if isRefusalResponse(normalized, safety: safety) {
            return .refusal
        }
        return .answer
    }

    private func isRefusalResponse(
        _ normalizedText: String,
        safety: AssistantResponse.SafetyMetadata?
    ) -> Bool {
        if let policy = safety?.policyRefusal, !policy.isEmpty {
            return true
        }

        let refusalSignals = [
            "i don’t have enough verified information",
            "i don't have enough verified information",
            "i don’t have enough information",
            "i don't have enough information",
            "i can’t confirm",
            "i can't confirm",
            "consult your care team",
            "consult your healthcare provider"
        ]
        return refusalSignals.contains(where: { normalizedText.contains($0) })
    }

    private func isClarificationResponse(_ normalizedText: String) -> Bool {
        let clarificationSignals = [
            "please share both medicine names",
            "which meds",
            "which medications",
            "exact medication names",
            "strengths, and timing",
            "what info i need",
            "i can’t confirm safely without"
        ]
        return clarificationSignals.contains(where: { normalizedText.contains($0) })
    }

    // MARK: - Error Types

    enum VoiceError: Error {
        case recognitionRequestFailed
        case audioSessionFailed
    }

    func provideEvidencePromptHint() {
        statusMessage = "Provide a report or guideline excerpt in your next message."
    }
}

// MARK: - API Response

struct AssistantResponse: Codable {
    let text: String
    let ddiWarnings: [DDIWarning]?
    let medications: [String]?
    let safety: SafetyMetadata?
    let clarification: ClarificationContract?

    struct DDIWarning: Codable, Identifiable {
        var id: String { "\(drug1)-\(drug2)" }
        let drug1: String
        let drug2: String
        let severity: String
        let description: String
    }

    struct SafetyMetadata: Codable {
        let blocked: Bool?
        let reason: String?
        let trimmed: Bool?
        let trimReason: String?
        let policyRefusal: String?
        let blockCategories: [String]?
        let trimCategories: [String]?
        let refusedNoCitation: Bool?

        enum CodingKeys: String, CodingKey {
            case blocked
            case reason
            case trimmed
            case trimReason = "trim_reason"
            case policyRefusal = "policy_refusal"
            case blockCategories = "block_categories"
            case trimCategories = "trim_categories"
            case refusedNoCitation = "refused_no_citation"
        }
    }

    struct ClarificationOption: Codable {
        let value: String
        let label: String
        let examples: [String]?
    }

    struct ClarificationContract: Codable {
        let needsClarification: Bool?
        let clarificationType: String?
        let question: String?
        let targetField: String?
        let options: [ClarificationOption]?
        let allowFreeText: Bool?
        let expectedContextKey: String?

        enum CodingKeys: String, CodingKey {
            case needsClarification = "needs_clarification"
            case clarificationType = "clarification_type"
            case question
            case targetField = "target_field"
            case options
            case allowFreeText = "allow_free_text"
            case expectedContextKey = "expected_context_key"
        }
    }
}

// MARK: - API Service Extension

extension APIService {
    func queryAssistant(query: String) async throws -> AssistantResponse {
        // This would call the MedBuddy AI backend
        let endpoint = "/api/v1/assistant/query"
        let body = ["query": query]

        return try await post(endpoint: endpoint, body: body)
    }

    func queryAssistant(
        query: String,
        voiceProfile: VoiceAssistantManager.VoiceProfile,
        provider: String?,
        context: [String: Any] = [:]
    ) async throws -> AssistantResponse {
        let endpoint = "/api/v1/assistant/query"
        var body: [String: Any] = [
            "query": query,
            "voice_profile": voiceProfile.backendVoiceProfile
        ]
        if let provider, !provider.isEmpty {
            body["speech_provider"] = provider
        }
        if !context.isEmpty {
            body["context"] = context
        }
        return try await post(endpoint: endpoint, body: body)
    }

    func refineTranscriptWithAIToolkit(transcript: String) async throws -> String {
        let endpoint = "/api/v1/voice/transcribe"
        let body: [String: Any] = [
            "transcript_hint": transcript,
            "provider": "ai_toolkit"
        ]

        do {
            let response: AIToolkitTranscriptionResponse = try await post(endpoint: endpoint, body: body)
            return response.text
        } catch {
            return transcript
        }
    }

    func synthesizeSpeechWithAIToolkit(
        text: String,
        voiceProfile: VoiceAssistantManager.VoiceProfile
    ) async throws -> AssistantSpeakResponse {
        let endpoint = "/api/v1/assistant/speak"
        var queryItems = [
            URLQueryItem(name: "text", value: text),
            URLQueryItem(name: "voice_profile", value: voiceProfile.backendVoiceProfile),
            URLQueryItem(name: "return_audio_base64", value: "true"),
        ]
        if let devUserID = ProcessInfo.processInfo.environment["MEDBUDDY_DEV_USER_ID"],
           !devUserID.isEmpty {
            queryItems.append(URLQueryItem(name: "user_id", value: devUserID))
        }
        if let devSpeechProvider = ProcessInfo.processInfo.environment["MEDBUDDY_SPEECH_PROVIDER"],
           !devSpeechProvider.isEmpty {
            queryItems.append(URLQueryItem(name: "speech_provider", value: devSpeechProvider))
        }
        if let speechProvider = VoiceAssistantManager.SpeechProvider.aiToolkit.backendSpeechProvider,
           !speechProvider.isEmpty {
            queryItems.append(URLQueryItem(name: "speech_provider", value: speechProvider))
        }
        return try await postWithQuery(endpoint: endpoint, queryItems: queryItems)
    }

    func queryAssistantVoice(
        audioData: Data,
        mimeType: String = "audio/m4a",
        voiceProfile: String? = nil,
        speechProvider: String? = nil,
        context: [String: Any] = [:]
    ) async throws -> AssistantVoiceResponse {
        let endpoint = "/api/v1/assistant/voice_query"
        let contextJSON = try JSONSerialization.data(withJSONObject: context, options: [])
        let contextString = String(data: contextJSON, encoding: .utf8) ?? "{}"
        var fields: [String: String] = [
            "mime_type": mimeType,
            "context": contextString
        ]
        if let voiceProfile, !voiceProfile.isEmpty {
            fields["voice_profile"] = voiceProfile
        }
        if let speechProvider, !speechProvider.isEmpty {
            fields["speech_provider"] = speechProvider
        }

        return try await postMultipart(
            endpoint: endpoint,
            fields: fields,
            fileField: "audio",
            fileName: "voice_message.m4a",
            mimeType: mimeType,
            fileData: audioData
        )
    }
}

struct AIToolkitTranscriptionResponse: Codable {
    let text: String
    let confidence: Double?
}

struct AIToolkitSynthesisResponse: Codable {
    let audioBase64: String?
    let audioURL: String?
    let format: String?

    enum CodingKeys: String, CodingKey {
        case audioBase64 = "audio_base64"
        case audioURL = "audio_url"
        case format
    }
}

struct AssistantSpeakResponse: Codable {
    let text: String
    let audioURL: String?
    let audioBase64: String?
    let voiceProfile: String?
    let voice: String?
    let provider: String?
    let audioAvailable: Bool?
    let cacheHit: Bool?

    enum CodingKeys: String, CodingKey {
        case text
        case audioURL = "audio_url"
        case audioBase64 = "audio_base64"
        case voiceProfile = "voice_profile"
        case voice
        case provider
        case audioAvailable = "audio_available"
        case cacheHit = "cache_hit"
    }
}

struct AssistantVoiceResponse: Codable {
    let text: String
    let audioBase64: String?
    let audioURL: String?
    let safety: AssistantResponse.SafetyMetadata?
    let clarification: AssistantResponse.ClarificationContract?

    enum CodingKeys: String, CodingKey {
        case text
        case audioBase64 = "audio_base64"
        case audioURL = "audio_url"
        case safety
        case clarification
    }
}
