/*
 Core app views used by the main tab and authentication flow.
*/

import SwiftUI
#if canImport(UIKit)
import UIKit
#endif
#if canImport(AuthenticationServices)
import AuthenticationServices
#endif
#if canImport(Vision)
import Vision
#endif
#if canImport(VisionKit)
import VisionKit
#endif

// MARK: - Authentication

struct AuthenticationView: View {
    @EnvironmentObject private var authManager: AuthenticationManager
    @State private var showingBiometricError = false
    @State private var biometricErrorMessage = "Biometric authentication failed."
    @State private var isAppleSignInPending = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 28) {
                Spacer()

                VStack(spacing: 14) {
                    Image(systemName: "cross.case.fill")
                        .font(.system(size: 64))
                        .foregroundStyle(.blue.gradient)

                    Text("My Med Buddy")
                        .font(.largeTitle.bold())

                    Text("Medication tracking and safety support.")
                        .font(.subheadline)
                        .foregroundColor(.secondary)
                }

                VStack(spacing: 12) {
                    Text("Quick profile setup")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity, alignment: .leading)

#if canImport(AuthenticationServices)
                    SignInWithAppleButton(.signIn) { request in
                        request.requestedScopes = [.fullName, .email]
                    } onCompletion: { result in
                        handleAppleSignIn(result)
                    }
                    .signInWithAppleButtonStyle(.black)
                    .frame(height: 52)
                    .disabled(isAppleSignInPending)
#endif

                    Button {
                        Task {
                            let unlocked = await authManager.authenticateWithBiometrics(
                                reason: "Create your My Med Buddy profile quickly with Face ID / Touch ID."
                            )
                            await MainActor.run {
                                if unlocked {
                                    authManager.signInDemo()
                                } else {
                                    biometricErrorMessage = authManager.authError ?? "Biometric authentication failed."
                                    showingBiometricError = true
                                }
                            }
                        }
                    } label: {
                        HStack {
                            Image(systemName: "faceid")
                            Text("Quick Start with Face ID / Touch ID")
                        }
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                        .padding()
                        .background(Color(.secondarySystemBackground))
                        .foregroundColor(.primary)
                        .cornerRadius(12)
                    }

                    Button {
                        authManager.signInDemo()
                        if !authManager.isAuthenticated {
                            let message = authManager.authError ?? "Unable to continue manually right now."
                            biometricErrorMessage = message
                            showingBiometricError = true
                        }
                    } label: {
                        Text("Continue Manually")
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding()
                            .background(Color.blue)
                            .foregroundColor(.white)
                            .cornerRadius(12)
                    }
                }

                Text("Use Apple ID + Face ID for the fastest onboarding.")
                    .font(.caption)
                    .foregroundColor(.secondary)

                Spacer()
            }
            .padding()
            .navigationBarHidden(true)
            .alert("Authentication Error", isPresented: $showingBiometricError) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(biometricErrorMessage)
            }
        }
    }

#if canImport(AuthenticationServices)
    private func handleAppleSignIn(_ result: Result<ASAuthorization, Error>) {
        switch result {
        case .success(let authorization):
            guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential else {
                biometricErrorMessage = "Apple ID sign-in did not return a valid credential."
                showingBiometricError = true
                return
            }

            isAppleSignInPending = true
            Task {
                let unlocked = await authManager.authenticateWithBiometrics(
                    reason: "Confirm Face ID / Touch ID to finish your quick profile."
                )

                await MainActor.run {
                    isAppleSignInPending = false
                    guard unlocked else {
                        biometricErrorMessage = authManager.authError ?? "Face ID / Touch ID verification was cancelled."
                        showingBiometricError = true
                        return
                    }

                    let displayName = appleDisplayName(from: credential)
                    authManager.signInWithApple(
                        appleUserID: credential.user,
                        displayName: displayName,
                        email: credential.email
                    )
                }
            }
        case .failure(let error):
            biometricErrorMessage = error.localizedDescription
            showingBiometricError = true
        }
    }

    private func appleDisplayName(from credential: ASAuthorizationAppleIDCredential) -> String? {
        guard let fullName = credential.fullName else { return nil }
        let formatted = PersonNameComponentsFormatter().string(from: fullName)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return formatted.isEmpty ? nil : formatted
    }
#endif
}

// MARK: - Home

struct HomeView: View {
    @EnvironmentObject private var medicationStore: MedicationStore
    @EnvironmentObject private var voiceAssistant: VoiceAssistantManager
    @State private var assistantPrompt = ""

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    statsSection
                    assistantSection
                    dueTodaySection
                    upcomingRemindersSection
                }
                .padding()
            }
            .navigationTitle("Dashboard")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    NavigationLink {
                        SettingsView()
                    } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
        }
    }

    private var assistantSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Ask My Med Buddy")
                    .font(.headline)
                Spacer()
                HStack(spacing: 8) {
                    Text("Voice: \(voiceAssistant.displayedVoiceProfileName)")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    NavigationLink("Change") {
                        SettingsView()
                    }
                    .font(.caption.weight(.semibold))
                }
            }

            TextField("Ask about medications, reminders, interactions, or instructions...", text: $assistantPrompt, axis: .vertical)
                .textFieldStyle(.roundedBorder)
                .lineLimit(2...4)

            HStack(spacing: 10) {
                Button {
                    Task {
                        let prompt = assistantPrompt.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !prompt.isEmpty else { return }
                        if voiceAssistant.isAwaitingClarification {
                            await voiceAssistant.submitClarificationDetails(prompt)
                        } else {
                            await voiceAssistant.askAssistant(prompt)
                        }
                        assistantPrompt = ""
                    }
                } label: {
                    HStack {
                        Image(systemName: "sparkles")
                        Text(voiceAssistant.isProcessing ? "Thinking..." : "Ask My Med Buddy")
                    }
                    .font(.subheadline.weight(.semibold))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                    .background(Color.blue)
                    .foregroundColor(.white)
                    .cornerRadius(10)
                }
                .disabled(assistantPrompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || voiceAssistant.isProcessing)

                Button {
                    voiceAssistant.startListening()
                } label: {
                    Image(systemName: "mic.fill")
                        .font(.subheadline.weight(.semibold))
                        .padding(10)
                        .background(Color(.secondarySystemBackground))
                        .cornerRadius(10)
                }
                .accessibilityLabel("Start Voice Listening")
            }

            AssistantRuntimeFeedbackView()
        }
    }

    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Today")
                .font(.headline)

            HStack(spacing: 12) {
                DashboardStatCard(
                    title: "Active",
                    value: "\(medicationStore.activeMedications.count)",
                    color: .blue
                )

                DashboardStatCard(
                    title: "Due Today",
                    value: "\(medicationStore.dueTodayMedications.count)",
                    color: .orange
                )

                DashboardStatCard(
                    title: "Reminders",
                    value: "\(medicationStore.upcomingReminders(limit: 99).count)",
                    color: .green
                )
            }
        }
    }

    private var dueTodaySection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Due Today")
                .font(.headline)

            if medicationStore.dueTodayMedications.isEmpty {
                EmptyStateCard(text: "No medications due today.")
            } else {
                ForEach(medicationStore.dueTodayMedications.prefix(4)) { medication in
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(medication.name)
                                .font(.subheadline.weight(.semibold))
                            Text("\(medication.formattedDosage) • \(medication.frequency.rawValue)")
                                .font(.caption)
                                .foregroundColor(.secondary)
                        }
                        Spacer()
                        Image(systemName: medication.route.icon)
                            .foregroundColor(.blue)
                    }
                    .padding()
                    .background(Color(.secondarySystemBackground))
                    .cornerRadius(10)
                }
            }
        }
    }

    private var upcomingRemindersSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Upcoming Reminders")
                .font(.headline)

            let reminders = medicationStore.upcomingReminders(limit: 4)
            if reminders.isEmpty {
                EmptyStateCard(text: "No upcoming reminders.")
            } else {
                ForEach(reminders) { reminder in
                    let medicationName = medicationStore.medication(with: reminder.medicationId)?.name ?? "Unknown Medication"
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(medicationName)
                                .font(.subheadline.weight(.semibold))
                            Text(reminder.time.formatted(date: .omitted, time: .shortened))
                                .font(.caption)
                                .foregroundColor(.secondary)
                        }
                        Spacer()
                        Text(reminder.repeatInterval.rawValue)
                            .font(.caption2)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 4)
                            .background(Color.blue.opacity(0.12))
                            .cornerRadius(8)
                    }
                    .padding()
                    .background(Color(.secondarySystemBackground))
                    .cornerRadius(10)
                }
            }
        }
    }
}

// MARK: - Medication AI

struct MedicationAssistantView: View {
    @Environment(\.appTheme) private var theme
    @EnvironmentObject private var medicationStore: MedicationStore
    @EnvironmentObject private var voiceAssistant: VoiceAssistantManager

    @State private var selectedMedicationId: UUID?
    @State private var customPrompt = ""

    private var selectedMedicationName: String {
        if let selectedMedicationId,
           let medication = medicationStore.medication(with: selectedMedicationId) {
            return medication.name
        }
        return medicationStore.medications.first?.name ?? "my medication"
    }

    private var activeMedicationNames: [String] {
        let names = medicationStore.activeMedications.map(\.name)
        return names.isEmpty ? medicationStore.medications.map(\.name) : names
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: theme.spacing.lg) {
                    PanelCard {
                        VStack(alignment: .leading, spacing: theme.spacing.sm) {
                            Text("Medication AI Assistant")
                                .font(theme.typography.headline)
                                .foregroundStyle(theme.colors.textPrimary)

                            Text("Ask about side effects, interactions, food cautions (including grapefruit), alcohol safety, and timing guidance.")
                                .font(theme.typography.supporting)
                                .foregroundStyle(theme.colors.textSecondary)

                            if medicationStore.medications.isEmpty {
                                Text("Add medications to personalize answers. General safety questions still work.")
                                    .font(theme.typography.supporting)
                                    .foregroundStyle(theme.colors.textSecondary)
                            } else {
                                Picker("Medication Context", selection: $selectedMedicationId) {
                                    ForEach(medicationStore.medications) { medication in
                                        Text(medication.name).tag(Optional(medication.id))
                                    }
                                }
                            }

                            HStack {
                                Text("Voice Reply")
                                    .font(theme.typography.body)
                                    .foregroundStyle(theme.colors.textPrimary)
                                Spacer()
                                HStack(spacing: theme.spacing.sm) {
                                    Text(voiceAssistant.displayedVoiceProfileName)
                                        .font(theme.typography.supporting)
                                        .foregroundStyle(theme.colors.textSecondary)
                                    NavigationLink("Change") {
                                        SettingsView()
                                    }
                                    .font(theme.typography.caption.weight(.semibold))
                                }
                            }
                        }
                    }

                    PanelCard {
                        VStack(alignment: .leading, spacing: theme.spacing.sm) {
                            Text("Quick Questions")
                                .font(theme.typography.headline)
                                .foregroundStyle(theme.colors.textPrimary)

                            ForEach(MedicationAIPromptTemplate.allCases) { template in
                                SecondaryButton(title: template.title, icon: template.icon) {
                                    let prompt = template.prompt(
                                        medicationName: selectedMedicationName,
                                        activeMedicationNames: activeMedicationNames
                                    )
                                    submitPrompt(prompt)
                                }

                                Text(template.subtitle)
                                    .font(theme.typography.supporting)
                                    .foregroundStyle(theme.colors.textSecondary)
                            }
                        }
                    }

                    PanelCard(altStyle: true) {
                        VStack(alignment: .leading, spacing: theme.spacing.sm) {
                            Text("Ask Custom Question")
                                .font(theme.typography.headline)
                                .foregroundStyle(theme.colors.textPrimary)

                            TextField("Type your medication question...", text: $customPrompt, axis: .vertical)
                                .lineLimit(2...5)
                                .padding(theme.spacing.md)
                                .background(theme.colors.panel)
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10)
                                        .stroke(theme.colors.strokeHairline, lineWidth: 1)
                                )
                                .clipShape(RoundedRectangle(cornerRadius: 10))

                            HStack(spacing: theme.spacing.sm) {
                                PrimaryButton(title: voiceAssistant.isProcessing ? "Thinking..." : "Ask My Med Buddy", icon: "sparkles") {
                                    submitPrompt(customPrompt)
                                    customPrompt = ""
                                }
                                .disabled(customPrompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || voiceAssistant.isProcessing)

                                SecondaryButton(title: "Voice", icon: "mic.fill") {
                                    voiceAssistant.startListening()
                                }
                                .accessibilityLabel("Start voice capture")
                            }
                        }
                    }

                    AssistantRuntimeFeedbackView()

                    StatusCard(
                        title: "Safety Note",
                        level: .caution,
                        message: "AI guidance is educational only. For urgent symptoms or severe reactions, call emergency services or contact your clinician/pharmacist."
                    )
                }
            }
            .padding(.horizontal, theme.spacing.lg)
            .padding(.vertical, theme.spacing.md)
            .background(theme.colors.bgPrimary.ignoresSafeArea())
            .navigationTitle("Medication AI")
            .onAppear {
                if selectedMedicationId == nil {
                    selectedMedicationId = medicationStore.medications.first?.id
                }
            }
            .onChange(of: medicationStore.medications) { _, medications in
                if medications.isEmpty {
                    selectedMedicationId = nil
                } else if selectedMedicationId == nil || medicationStore.medication(with: selectedMedicationId ?? UUID()) == nil {
                    selectedMedicationId = medications.first?.id
                }
            }
        }
    }

    private func submitPrompt(_ prompt: String) {
        let trimmedPrompt = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedPrompt.isEmpty else { return }
        Task {
            if voiceAssistant.isAwaitingClarification {
                await voiceAssistant.submitClarificationDetails(trimmedPrompt)
            } else {
                await voiceAssistant.askAssistant(trimmedPrompt)
            }
        }
    }
}

private struct AssistantRuntimeFeedbackView: View {
    @EnvironmentObject private var voiceAssistant: VoiceAssistantManager
    @State private var optionalMedicationName = ""

    var body: some View {
        Group {
            if voiceAssistant.isProcessing {
                StatusCard(
                    title: "EVE Is Reviewing",
                    level: .info,
                    message: "Checking evidence and safety guardrails before responding."
                )
            } else if let errorMessage = voiceAssistant.errorMessage, !errorMessage.isEmpty {
                StatusCard(
                    title: "Request Error",
                    level: .major,
                    message: errorMessage
                )
            } else if let response = voiceAssistant.lastResponse, !response.isEmpty {
                StatusCard(
                    title: statusTitle(for: voiceAssistant.lastAssistantState),
                    level: statusLevel(for: voiceAssistant.lastAssistantState),
                    message: response
                ) {
                    VStack(alignment: .leading, spacing: 8) {
                        if let clarification = voiceAssistant.lastClarificationContract,
                           clarification.needsClarification == true {
                            clarificationControls(clarification)
                        }

                        if shouldShowEvidenceHint {
                            SecondaryButton(title: "Provide a report or guideline excerpt", icon: "doc.text.magnifyingglass") {
                                voiceAssistant.provideEvidencePromptHint()
                            }
                        }

                        if let safetyLine = safetySummaryLine {
                            Text(safetyLine)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            } else {
                StatusCard(
                    title: "Latest Response",
                    level: .info,
                    message: "No response yet."
                )
            }
        }
        .onChange(of: voiceAssistant.lastClarificationContract?.question) { _, _ in
            optionalMedicationName = ""
        }
    }

    @ViewBuilder
    private func clarificationControls(_ clarification: AssistantResponse.ClarificationContract) -> some View {
        let options = clarification.options ?? []
        let allowFreeText = clarification.allowFreeText ?? true
        VStack(alignment: .leading, spacing: 8) {
            if let question = clarification.question, !question.isEmpty {
                Text(question)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            if allowFreeText {
                TextField(
                    "Exact medication details (e.g., 50mg atorvastatin in the morning)",
                    text: $optionalMedicationName
                )
                .textFieldStyle(.roundedBorder)
                .submitLabel(.send)
                .onSubmit {
                    let details = optionalMedicationName.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !details.isEmpty else { return }
                    Task {
                        await voiceAssistant.submitClarificationDetails(details)
                        optionalMedicationName = ""
                    }
                }
            }

            if options.isEmpty {
                Text("Provide the exact medication class or medication details to continue.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 8)], spacing: 8) {
                    ForEach(options, id: \.value) { option in
                        Button {
                            let medication = optionalMedicationName.trimmingCharacters(in: .whitespacesAndNewlines)
                            Task {
                                await voiceAssistant.submitClarificationSelection(
                                    option,
                                    medicationName: medication.isEmpty ? nil : medication
                                )
                                optionalMedicationName = ""
                            }
                        } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(option.label)
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.primary)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                if let firstExample = option.examples?.first, !firstExample.isEmpty {
                                    Text(firstExample)
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 8)
                            .background(Color(.secondarySystemBackground))
                            .overlay(
                                RoundedRectangle(cornerRadius: 10)
                                    .stroke(Color(.separator), lineWidth: 1)
                            )
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                        .disabled(voiceAssistant.isProcessing)
                        .accessibilityLabel("Select \(option.label) clarification")
                    }
                }
            }

            if allowFreeText {
                Button {
                    let details = optionalMedicationName.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !details.isEmpty else { return }
                    Task {
                        await voiceAssistant.submitClarificationDetails(details)
                        optionalMedicationName = ""
                    }
                } label: {
                    HStack {
                        Image(systemName: "paperplane.fill")
                        Text("Send Details")
                    }
                    .font(.caption.weight(.semibold))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                    .background(Color.blue.opacity(0.12))
                    .foregroundStyle(Color.blue)
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                }
                .buttonStyle(.plain)
                .disabled(
                    voiceAssistant.isProcessing ||
                    optionalMedicationName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                )
            }
        }
    }

    private var shouldShowEvidenceHint: Bool {
        voiceAssistant.lastAssistantState == .blocked ||
        voiceAssistant.lastAssistantState == .refusal ||
        voiceAssistant.lastResponseBlockedByEvidenceGuard
    }

    private var safetySummaryLine: String? {
        guard let safety = voiceAssistant.lastSafetyMetadata else {
            return nil
        }
        var tags: [String] = []
        if let blockCategories = safety.blockCategories {
            tags.append(contentsOf: blockCategories.map { "block:\($0)" })
        }
        if let trimCategories = safety.trimCategories {
            tags.append(contentsOf: trimCategories.map { "trim:\($0)" })
        }
        guard !tags.isEmpty else {
            return nil
        }
        return "Safety tags: \(tags.joined(separator: ", "))"
    }

    private func statusTitle(for state: VoiceAssistantManager.AssistantState) -> String {
        switch state {
        case .refusal:
            return "Need Verified Evidence"
        case .clarification:
            return "Need More Details"
        case .blocked:
            return "Safety Guardrail Applied"
        case .error:
            return "Request Error"
        case .processing:
            return "EVE Is Reviewing"
        case .answer, .idle:
            return "Latest Response"
        }
    }

    private func statusLevel(for state: VoiceAssistantManager.AssistantState) -> SafetyLevel {
        switch state {
        case .blocked, .error:
            return .major
        case .refusal:
            return .caution
        case .clarification, .processing, .answer, .idle:
            return .info
        }
    }
}

private enum MedicationAIPromptTemplate: String, CaseIterable, Identifiable {
    case sideEffects
    case interactions
    case foodInteractions
    case alcoholSafety
    case missedDose

    var id: String { rawValue }

    var title: String {
        switch self {
        case .sideEffects: return "Side Effects"
        case .interactions: return "Drug Interactions"
        case .foodInteractions: return "Food Interactions"
        case .alcoholSafety: return "Alcohol Safety"
        case .missedDose: return "Missed Dose"
        }
    }

    var subtitle: String {
        switch self {
        case .sideEffects: return "Common vs serious effects and warning signs."
        case .interactions: return "Potential medication conflicts to discuss with your pharmacist."
        case .foodInteractions: return "Diet cautions such as grapefruit and meal timing."
        case .alcoholSafety: return "Whether alcohol raises risk with your medication."
        case .missedDose: return "General next-step guidance when a dose is missed."
        }
    }

    var icon: String {
        switch self {
        case .sideEffects: return "exclamationmark.triangle"
        case .interactions: return "pills.circle"
        case .foodInteractions: return "fork.knife"
        case .alcoholSafety: return "wineglass"
        case .missedDose: return "clock.badge.questionmark"
        }
    }

    func prompt(medicationName: String, activeMedicationNames: [String]) -> String {
        switch self {
        case .sideEffects:
            return "For \(medicationName), summarize common side effects, serious warning signs, and when to contact a clinician."
        case .interactions:
            let combined = activeMedicationNames.isEmpty ? medicationName : activeMedicationNames.joined(separator: ", ")
            return "Check medication interactions for this list: \(combined). Highlight major risks and what to discuss with a pharmacist."
        case .foodInteractions:
            return "For \(medicationName), what food interactions should I know, including grapefruit, caffeine, and meal timing?"
        case .alcoholSafety:
            return "Is alcohol safe with \(medicationName)? Explain key risks and safer alternatives."
        case .missedDose:
            return "If I miss a dose of \(medicationName), what general guidance should I follow before talking to my care team?"
        }
    }
}

// MARK: - Medications

struct MedicationsView: View {
    @Environment(\.appTheme) private var theme
    @EnvironmentObject private var medicationStore: MedicationStore

    @State private var showingAddMedication = false
    @State private var showingInteractionsReview = false
    @State private var searchText = ""

    private var filteredMedications: [Medication] {
        let trimmed = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return medicationStore.medications }
        return medicationStore.medications.filter { medication in
            medication.name.localizedCaseInsensitiveContains(trimmed) ||
            medication.genericName.localizedCaseInsensitiveContains(trimmed) ||
            medication.formattedDosage.localizedCaseInsensitiveContains(trimmed)
        }
    }

    private var safetyModel: SafetyStripModel {
        SafetyStripModel(
            majorIssues: medicationStore.medications.filter { medicationSafetyStatus(for: $0) == .major }.count,
            cautionIssues: medicationStore.medications.filter { medicationSafetyStatus(for: $0) == .caution }.count,
            nextDoseDue: nextDoseDueText,
            overdueReminders: overdueReminderCount
        )
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: theme.spacing.md) {
                ScrollView {
                    VStack(alignment: .leading, spacing: theme.spacing.lg) {
                        SafetyStrip(model: safetyModel) {
                            showingInteractionsReview = true
                        }

                        if filteredMedications.isEmpty {
                            StatusCard(
                                title: "No Medications Found",
                                level: .info,
                                message: searchText.isEmpty
                                    ? "Add medications to start interaction and safety monitoring."
                                    : "No medication matched your search."
                            ) {
                                PrimaryButton(title: "Add Medication", icon: "plus") {
                                    showingAddMedication = true
                                }
                            }
                        } else {
                            ForEach(filteredMedications) { medication in
                                NavigationLink {
                                    MedicationDetailView(medicationID: medication.id)
                                } label: {
                                    medicationCard(medication)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                    .padding(.horizontal, theme.spacing.lg)
                    .padding(.top, theme.spacing.md)
                }

                PrimaryButton(title: "Add Medication", icon: "plus") {
                    showingAddMedication = true
                }
                .padding(.horizontal, theme.spacing.lg)
                .padding(.bottom, theme.spacing.md)
            }
            .background(theme.colors.bgPrimary.ignoresSafeArea())
            .navigationTitle("Medications")
            .searchable(text: $searchText, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search medications")
            .sheet(isPresented: $showingAddMedication) {
                MedicationEditorSheet(title: "Add Medication", initialMedication: nil) { medication in
                    medicationStore.addMedication(medication)
                }
            }
            .sheet(isPresented: $showingInteractionsReview) {
                NavigationStack {
                    InteractionsView()
                }
            }
        }
    }

    private func medicationCard(_ medication: Medication) -> some View {
        let level = medicationSafetyStatus(for: medication)
        return PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                HStack(alignment: .firstTextBaseline, spacing: theme.spacing.sm) {
                    VStack(alignment: .leading, spacing: theme.spacing.xs) {
                        Text(medication.name)
                            .font(theme.typography.bodyStrong)
                            .foregroundStyle(theme.colors.textPrimary)
                        Text("\(medication.formattedDosage) • \(medication.frequency.rawValue)")
                            .font(theme.typography.supporting)
                            .foregroundStyle(theme.colors.textSecondary)
                    }
                    Spacer()
                    StatusBadge(level: level)
                }

                Text(medicationSafetyReason(for: medication, level: level))
                    .font(theme.typography.supporting)
                    .foregroundStyle(theme.colors.textSecondary)
                    .lineLimit(1)
            }
        }
    }

    private func medicationSafetyStatus(for medication: Medication) -> SafetyLevel {
        if let interactions = medication.interactions {
            if interactions.contains(where: { $0.severity == .major || $0.severity == .contraindicated }) {
                return .major
            }
            if interactions.contains(where: { $0.severity == .moderate }) {
                return .caution
            }
        }

        let name = medication.name.lowercased()
        if name.contains("warfarin") || name.contains("digoxin") {
            return .caution
        }

        return .ok
    }

    private func medicationSafetyReason(for medication: Medication, level: SafetyLevel) -> String {
        let name = medication.name.lowercased()
        if name.contains("levothyroxine") {
            return "Separate from calcium or iron by 4 hours."
        }
        if name.contains("warfarin") {
            return "Avoid NSAIDs unless clinician or pharmacist confirms safety."
        }

        switch level {
        case .major:
            return "Avoid combining. Contact clinician or pharmacist."
        case .caution:
            return "Actionable caution found. Review timing and monitoring."
        case .info:
            return "Guidance available to improve safety coverage."
        case .ok:
            return "No known interactions found based on current list."
        }
    }

    private var nextDoseDueText: String {
        let dueTimes = medicationStore.medications.flatMap(\.scheduledTimes)
        guard let next = dueTimes.min() else { return "--" }
        return next.formatted(date: .omitted, time: .shortened)
    }

    private var overdueReminderCount: Int {
        let now = Date()
        let calendar = Calendar.current
        return medicationStore.reminders.filter { reminder in
            guard reminder.isEnabled else { return false }
            let components = calendar.dateComponents([.hour, .minute], from: reminder.time)
            guard let scheduled = calendar.date(bySettingHour: components.hour ?? 0, minute: components.minute ?? 0, second: 0, of: now) else {
                return false
            }
            return scheduled < now
        }.count
    }
}

// MARK: - Reminders

struct RemindersView: View {
    @Environment(\.appTheme) private var theme
    @EnvironmentObject private var medicationStore: MedicationStore
    @EnvironmentObject private var notificationManager: NotificationManager

    @State private var showingAddReminder = false
    @State private var showingNoMedicationAlert = false
    @State private var showingQuickAddMedication = false
    @State private var showingSafetyReview = false
    @State private var showingMedicationAI = false
    @State private var templateMedicationId: UUID?
    @State private var templateFeedbackMessage: String?

    private var safetyModel: SafetyStripModel {
        SafetyStripModel(
            majorIssues: overdueReminderCount,
            cautionIssues: dueSoonReminderCount,
            nextDoseDue: nextDoseDueText,
            overdueReminders: overdueReminderCount
        )
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: theme.spacing.lg) {
                    SafetyStrip(model: safetyModel) {
                        showingSafetyReview = true
                    }

                    if !medicationStore.medications.isEmpty {
                        PanelCard {
                            VStack(alignment: .leading, spacing: theme.spacing.md) {
                                Text("One-Tap Templates")
                                    .font(theme.typography.headline)
                                    .foregroundStyle(theme.colors.textPrimary)

                                Picker("Medication", selection: $templateMedicationId) {
                                    ForEach(medicationStore.medications) { medication in
                                        Text(medication.name).tag(Optional(medication.id))
                                    }
                                }

                                Text("Consistent timing reduces interaction risk.")
                                    .font(theme.typography.supporting)
                                    .foregroundStyle(theme.colors.textSecondary)

                                ForEach(ReminderTemplate.allCases) { template in
                                    SecondaryButton(title: template.title, icon: template.icon) {
                                        applyTemplate(template)
                                    }
                                }

                                SecondaryButton(title: "Ask My Med Buddy About Safety", icon: "brain.head.profile") {
                                    showingMedicationAI = true
                                }

                                if let templateFeedbackMessage {
                                    Text(templateFeedbackMessage)
                                        .font(theme.typography.supporting)
                                        .foregroundStyle(theme.colors.textSecondary)
                                }
                            }
                        }
                    }

                    if medicationStore.reminders.isEmpty {
                        StatusCard(
                            title: "No Reminders Yet",
                            level: .info,
                            message: "Consistent timing reduces interaction risk."
                        ) {
                            PrimaryButton(title: "Create Reminder", icon: "plus") {
                                if medicationStore.medications.isEmpty {
                                    showingNoMedicationAlert = true
                                } else {
                                    showingAddReminder = true
                                }
                            }
                        }
                    } else {
                        ForEach(medicationStore.reminders) { reminder in
                            reminderCard(reminder)
                        }
                    }
                }
                .padding(.horizontal, theme.spacing.lg)
                .padding(.vertical, theme.spacing.md)
            }
            .background(theme.colors.bgPrimary.ignoresSafeArea())
            .navigationTitle("Reminders")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button {
                        if medicationStore.medications.isEmpty {
                            showingNoMedicationAlert = true
                        } else {
                            showingAddReminder = true
                        }
                    } label: {
                        Image(systemName: "plus")
                    }
                }
            }
            .sheet(isPresented: $showingAddReminder) {
                ReminderEditorSheet(medications: medicationStore.medications) { reminder in
                    medicationStore.addReminder(reminder)
                    scheduleNotification(for: reminder)
                }
            }
            .sheet(isPresented: $showingQuickAddMedication) {
                MedicationEditorSheet(title: "Add Medication", initialMedication: nil) { medication in
                    medicationStore.addMedication(medication)
                    showingAddReminder = true
                }
            }
            .sheet(isPresented: $showingSafetyReview) {
                NavigationStack {
                    InteractionsView()
                }
            }
            .sheet(isPresented: $showingMedicationAI) {
                NavigationStack {
                    MedicationAssistantView()
                }
            }
            .alert("Add a Medication First", isPresented: $showingNoMedicationAlert) {
                Button("Add Medication") {
                    showingQuickAddMedication = true
                }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("Create at least one medication in the Medications tab before adding reminders.")
            }
            .onAppear {
                initializeTemplateMedicationIfNeeded()
            }
            .onChange(of: medicationStore.medications) { _, _ in
                initializeTemplateMedicationIfNeeded()
            }
        }
    }

    private func reminderCard(_ reminder: MedicationReminder) -> some View {
        let level = reminderSafetyLevel(for: reminder)
        let dueDate = nextDueDate(for: reminder)
        let medicationName = medicationStore.medication(with: reminder.medicationId)?.name ?? "Medication"

        return PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                HStack(alignment: .firstTextBaseline, spacing: theme.spacing.sm) {
                    Text(medicationName)
                        .font(theme.typography.bodyStrong)
                        .foregroundStyle(theme.colors.textPrimary)
                    Spacer()
                    StatusBadge(level: level)
                }

                HStack {
                    Text(dueDate.formatted(date: .omitted, time: .shortened))
                        .font(theme.typography.monoTime)
                        .foregroundStyle(theme.colors.textPrimary)
                    Spacer()
                    Text(reminder.repeatInterval.rawValue)
                        .font(theme.typography.caption)
                        .foregroundStyle(theme.colors.textSecondary)
                }

                Text(reminderStatusMessage(level: level, dueDate: dueDate))
                    .font(theme.typography.supporting)
                    .foregroundStyle(theme.colors.textSecondary)

                SecondaryButton(title: "Delete Reminder", icon: "trash") {
                    deleteReminder(reminder)
                }
            }
        }
    }

    private func reminderStatusMessage(level: SafetyLevel, dueDate: Date) -> String {
        switch level {
        case .major:
            return "Reminder overdue. Take action now and contact clinician/pharmacist if unsure."
        case .caution:
            return "Dose due soon. Prepare now to stay on schedule."
        case .info:
            return "Upcoming reminder at \(dueDate.formatted(date: .omitted, time: .shortened))."
        case .ok:
            return "Schedule is on track."
        }
    }

    private func deleteReminder(_ reminder: MedicationReminder) {
        if let notificationId = reminder.notificationId {
            notificationManager.cancelReminder(identifier: notificationId)
        }
        medicationStore.removeReminder(id: reminder.id)
    }

    private func initializeTemplateMedicationIfNeeded() {
        guard !medicationStore.medications.isEmpty else {
            templateMedicationId = nil
            return
        }

        if templateMedicationId == nil ||
            medicationStore.medication(with: templateMedicationId ?? UUID()) == nil {
            templateMedicationId = medicationStore.medications.first?.id
        }
    }

    private func applyTemplate(_ template: ReminderTemplate) {
        guard let medicationId = templateMedicationId ?? medicationStore.medications.first?.id else {
            showingNoMedicationAlert = true
            return
        }

        let templateReminders = template.makeReminders(for: medicationId, referenceDate: Date())
        var addedCount = 0
        var skippedCount = 0

        for reminder in templateReminders {
            if reminderAlreadyExists(reminder) {
                skippedCount += 1
                continue
            }
            medicationStore.addReminder(reminder)
            scheduleNotification(for: reminder)
            addedCount += 1
        }

        let medicationName = medicationStore.medication(with: medicationId)?.name ?? "medication"
        if addedCount == 0 {
            templateFeedbackMessage = "No new reminders were added for \(medicationName) because this template already exists."
        } else if skippedCount == 0 {
            templateFeedbackMessage = "Added \(addedCount) reminder\(addedCount == 1 ? "" : "s") for \(medicationName)."
        } else {
            templateFeedbackMessage = "Added \(addedCount) reminder\(addedCount == 1 ? "" : "s") for \(medicationName), skipped \(skippedCount) duplicates."
        }
    }

    private func scheduleNotification(for reminder: MedicationReminder) {
        Task {
            let medicationName = medicationStore.medication(with: reminder.medicationId)?.name ?? "Medication"
            let identifier = await notificationManager.scheduleMedicationReminder(
                for: reminder,
                medicationName: medicationName
            )
            medicationStore.updateReminderNotificationID(reminderID: reminder.id, notificationID: identifier)
        }
    }

    private func reminderAlreadyExists(_ candidate: MedicationReminder) -> Bool {
        let calendar = Calendar.current
        let candidateHour = calendar.component(.hour, from: candidate.time)
        let candidateMinute = calendar.component(.minute, from: candidate.time)

        return medicationStore.reminders.contains { reminder in
            guard reminder.medicationId == candidate.medicationId else { return false }
            guard reminder.repeatInterval == candidate.repeatInterval else { return false }
            let hour = calendar.component(.hour, from: reminder.time)
            let minute = calendar.component(.minute, from: reminder.time)
            return hour == candidateHour && minute == candidateMinute
        }
    }

    private func reminderSafetyLevel(for reminder: MedicationReminder) -> SafetyLevel {
        if isReminderOverdue(reminder) {
            return .major
        }
        if nextDueDate(for: reminder) <= Date().addingTimeInterval(60 * 60) {
            return .caution
        }
        return .info
    }

    private func nextDueDate(for reminder: MedicationReminder, referenceDate: Date = Date()) -> Date {
        let calendar = Calendar.current
        let hour = calendar.component(.hour, from: reminder.time)
        let minute = calendar.component(.minute, from: reminder.time)

        switch reminder.repeatInterval {
        case .every4Hours, .every6Hours, .every8Hours, .every12Hours:
            let intervalSeconds: TimeInterval
            switch reminder.repeatInterval {
            case .every4Hours:
                intervalSeconds = 4 * 60 * 60
            case .every6Hours:
                intervalSeconds = 6 * 60 * 60
            case .every8Hours:
                intervalSeconds = 8 * 60 * 60
            case .every12Hours:
                intervalSeconds = 12 * 60 * 60
            default:
                intervalSeconds = 24 * 60 * 60
            }

            var next = reminder.time
            while next <= referenceDate {
                next = next.addingTimeInterval(intervalSeconds)
            }
            return next

        case .weekly:
            var components = calendar.dateComponents([.yearForWeekOfYear, .weekOfYear], from: referenceDate)
            components.weekday = calendar.component(.weekday, from: reminder.time)
            components.hour = hour
            components.minute = minute
            let candidate = calendar.date(from: components) ?? referenceDate
            return candidate > referenceDate ? candidate : calendar.date(byAdding: .day, value: 7, to: candidate) ?? candidate

        default:
            let today = calendar.date(bySettingHour: hour, minute: minute, second: 0, of: referenceDate) ?? referenceDate
            return today > referenceDate ? today : calendar.date(byAdding: .day, value: 1, to: today) ?? today
        }
    }

    private func isReminderOverdue(_ reminder: MedicationReminder, referenceDate: Date = Date()) -> Bool {
        let calendar = Calendar.current
        let hour = calendar.component(.hour, from: reminder.time)
        let minute = calendar.component(.minute, from: reminder.time)
        let scheduledToday = calendar.date(bySettingHour: hour, minute: minute, second: 0, of: referenceDate) ?? referenceDate

        switch reminder.repeatInterval {
        case .none, .daily, .weekdays, .weekends, .weekly, .custom:
            return scheduledToday < referenceDate
        case .every4Hours, .every6Hours, .every8Hours, .every12Hours:
            return nextDueDate(for: reminder, referenceDate: referenceDate).addingTimeInterval(-5 * 60) < referenceDate
        }
    }

    private var overdueReminderCount: Int {
        medicationStore.reminders.filter { $0.isEnabled && isReminderOverdue($0) }.count
    }

    private var dueSoonReminderCount: Int {
        medicationStore.reminders.filter { reminder in
            guard reminder.isEnabled else { return false }
            guard !isReminderOverdue(reminder) else { return false }
            return nextDueDate(for: reminder) <= Date().addingTimeInterval(60 * 60)
        }.count
    }

    private var nextDoseDueText: String {
        let dueDates = medicationStore.reminders.filter(\.isEnabled).map { nextDueDate(for: $0) }
        guard let soonest = dueDates.min() else { return "--" }
        return soonest.formatted(date: .omitted, time: .shortened)
    }

    private enum ReminderTemplate: String, CaseIterable, Identifiable {
        case dailyMorning = "Daily Morning"
        case morningAndBedtime = "Morning + Bedtime"
        case morningNoonEvening = "Morning / Noon / Evening"
        case every8Hours = "Every 8 Hours"
        case every12Hours = "Every 12 Hours"
        case bedtimeOnly = "Before Bed"

        var id: String { rawValue }
        var title: String { rawValue }

        var icon: String {
            switch self {
            case .dailyMorning:
                return "sunrise.fill"
            case .morningAndBedtime:
                return "sun.max.fill"
            case .morningNoonEvening:
                return "clock.arrow.circlepath"
            case .every8Hours:
                return "8.circle.fill"
            case .every12Hours:
                return "12.circle.fill"
            case .bedtimeOnly:
                return "moon.stars.fill"
            }
        }

        func makeReminders(for medicationId: UUID, referenceDate: Date) -> [MedicationReminder] {
            let soundName = MedicationReminder.availableSounds.first ?? "Default"
            switch self {
            case .dailyMorning:
                return [dailyReminder(medicationId: medicationId, hour: 8, minute: 0, referenceDate: referenceDate, soundName: soundName)]
            case .morningAndBedtime:
                return [
                    dailyReminder(medicationId: medicationId, hour: 8, minute: 0, referenceDate: referenceDate, soundName: soundName),
                    dailyReminder(medicationId: medicationId, hour: 21, minute: 0, referenceDate: referenceDate, soundName: soundName)
                ]
            case .morningNoonEvening:
                return [
                    dailyReminder(medicationId: medicationId, hour: 8, minute: 0, referenceDate: referenceDate, soundName: soundName),
                    dailyReminder(medicationId: medicationId, hour: 12, minute: 0, referenceDate: referenceDate, soundName: soundName),
                    dailyReminder(medicationId: medicationId, hour: 18, minute: 0, referenceDate: referenceDate, soundName: soundName)
                ]
            case .every8Hours:
                return [intervalReminder(medicationId: medicationId, hour: 8, minute: 0, repeatInterval: .every8Hours, referenceDate: referenceDate, soundName: soundName)]
            case .every12Hours:
                return [intervalReminder(medicationId: medicationId, hour: 8, minute: 0, repeatInterval: .every12Hours, referenceDate: referenceDate, soundName: soundName)]
            case .bedtimeOnly:
                return [dailyReminder(medicationId: medicationId, hour: 21, minute: 0, referenceDate: referenceDate, soundName: soundName)]
            }
        }

        private func dailyReminder(
            medicationId: UUID,
            hour: Int,
            minute: Int,
            referenceDate: Date,
            soundName: String
        ) -> MedicationReminder {
            MedicationReminder(
                id: UUID(),
                medicationId: medicationId,
                time: makeDate(hour: hour, minute: minute, referenceDate: referenceDate),
                isEnabled: true,
                soundName: soundName,
                useVibration: true,
                repeatInterval: .daily,
                notificationId: nil
            )
        }

        private func intervalReminder(
            medicationId: UUID,
            hour: Int,
            minute: Int,
            repeatInterval: MedicationReminder.RepeatInterval,
            referenceDate: Date,
            soundName: String
        ) -> MedicationReminder {
            MedicationReminder(
                id: UUID(),
                medicationId: medicationId,
                time: makeDate(hour: hour, minute: minute, referenceDate: referenceDate),
                isEnabled: true,
                soundName: soundName,
                useVibration: true,
                repeatInterval: repeatInterval,
                notificationId: nil
            )
        }

        private func makeDate(hour: Int, minute: Int, referenceDate: Date) -> Date {
            Calendar.current.date(bySettingHour: hour, minute: minute, second: 0, of: referenceDate) ?? referenceDate
        }
    }
}

// MARK: - Profile

struct ProfileView: View {
    @Environment(\.appTheme) private var theme
    @EnvironmentObject private var authManager: AuthenticationManager
    @EnvironmentObject private var healthKitManager: HealthKitManager
    @EnvironmentObject private var medicationStore: MedicationStore

    @State private var selectedEHRProvider: EHRProvider = .epic
    @State private var showingDiagnosisSheet = false
    @State private var showingLogbook = false
    @State private var showingAddMedicationSheet = false
    @State private var showingBackendStatusSheet = false
    @State private var syncMessage: String?
    @State private var isEHRBusy = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    SafetyStrip(model: profileSafetyModel) {
                        showingBackendStatusSheet = true
                    }
                }

                Section {
                    PanelCard {
                        VStack(alignment: .leading, spacing: theme.spacing.sm) {
                            Text("Snapshot")
                                .font(theme.typography.headline)
                                .foregroundStyle(theme.colors.textPrimary)

                            HStack {
                                Text("Medications")
                                Spacer()
                                Text("\(medicationStore.activeMedications.count)")
                            }
                            .font(theme.typography.body)
                            .foregroundStyle(theme.colors.textSecondary)

                            HStack {
                                Text("Diagnosis Codes")
                                Spacer()
                                Text("\(medicationStore.diagnosisCodes.count)")
                            }
                            .font(theme.typography.body)
                            .foregroundStyle(theme.colors.textSecondary)

                            HStack {
                                Text("Last Sync")
                                Spacer()
                                Text(lastSyncText)
                            }
                            .font(theme.typography.body)
                            .foregroundStyle(theme.colors.textSecondary)

                            HStack {
                                Text("Overdue Reminders")
                                Spacer()
                                Text("\(profileSafetyModel.overdueReminders)")
                            }
                            .font(theme.typography.body)
                            .foregroundStyle(theme.colors.textSecondary)
                        }
                    }
                }

                Section("JARVIS Insights") {
                    ForEach(profileInsights) { insight in
                        StatusCard(
                            title: insight.title,
                            level: insight.level,
                            message: insight.message
                        )
                    }
                }

                Section("Quick Actions") {
                    PrimaryButton(title: "Add Medication", icon: "plus") {
                        showingAddMedicationSheet = true
                    }

                    SecondaryButton(title: "Run Safety Check", icon: "shield.checkered") {
                        showingBackendStatusSheet = true
                    }
                }

                Section("Profile Snapshot") {
                    HStack {
                        Label("Medications", systemImage: "pills.fill")
                        Spacer()
                        Text("\(medicationStore.activeMedications.count)")
                            .foregroundColor(.secondary)
                    }
                    HStack {
                        Label("Diagnosis Codes", systemImage: "cross.case.fill")
                        Spacer()
                        Text("\(medicationStore.diagnosisCodes.count)")
                            .foregroundColor(.secondary)
                    }
                    HStack {
                        Label("Last Updated", systemImage: "clock.arrow.circlepath")
                        Spacer()
                        Text(medicationStore.profileLastUpdated.formatted(date: .abbreviated, time: .shortened))
                            .foregroundColor(.secondary)
                    }
                }

                Section("Diagnosis Codes") {
                    if medicationStore.diagnosisCodes.isEmpty {
                        HStack {
                            Image(systemName: "info.circle")
                                .foregroundColor(.secondary)
                            Text("No diagnosis codes yet. Add manually or sync from EHR.")
                                .foregroundColor(.secondary)
                        }
                    } else {
                        ForEach(medicationStore.diagnosisCodes) { diagnosis in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Text(diagnosis.code)
                                        .font(.subheadline.weight(.semibold))
                                    Spacer()
                                    Text(diagnosis.codingSystem.rawValue)
                                        .font(.caption2)
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 3)
                                        .background(Color(.secondarySystemBackground))
                                        .cornerRadius(6)
                                }
                                Text(diagnosis.title)
                                    .font(.caption)
                                    .foregroundColor(.secondary)
                                Text(diagnosis.source.rawValue)
                                    .font(.caption2)
                                    .foregroundColor(.secondary)
                            }
                            .swipeActions(edge: .trailing) {
                                Button(role: .destructive) {
                                    medicationStore.removeDiagnosisCode(id: diagnosis.id)
                                } label: {
                                    Label("Delete", systemImage: "trash")
                                }
                            }
                        }
                    }

                    Button {
                        showingDiagnosisSheet = true
                    } label: {
                        Label("Add Diagnosis Code", systemImage: "plus.circle.fill")
                    }
                }

                Section("EHR Sync") {
                    Picker("Provider", selection: $selectedEHRProvider) {
                        ForEach(EHRProvider.allCases) { provider in
                            Text(provider.rawValue).tag(provider)
                        }
                    }

                    let connection = medicationStore.connection(for: selectedEHRProvider)
                    HStack {
                        Text("Connection")
                        Spacer()
                        Text(connection.isConnected ? "Connected" : "Not Connected")
                            .foregroundColor(connection.isConnected ? .green : .secondary)
                    }

                    if let patient = connection.patientDisplayName {
                        HStack {
                            Text("Patient")
                            Spacer()
                            Text(patient)
                                .foregroundColor(.secondary)
                        }
                    }

                    if let lastSyncAt = connection.lastSyncAt {
                        HStack {
                            Text("Last Sync")
                            Spacer()
                            Text(lastSyncAt.formatted(date: .abbreviated, time: .shortened))
                                .foregroundColor(.secondary)
                        }
                    }

                    HStack {
                        Button(connection.isConnected ? "Disconnect" : "Connect") {
                            Task {
                                await toggleEHRConnection(currentConnection: connection)
                            }
                        }
                        .disabled(isEHRBusy)

                        Spacer()

                        Button("Sync Now") {
                            Task {
                                await runEHRSync()
                            }
                        }
                        .disabled(!connection.isConnected || isEHRBusy)
                    }

                    if isEHRBusy {
                        HStack(spacing: 8) {
                            ProgressView()
                            Text("Communicating with \(selectedEHRProvider.rawValue)...")
                                .font(.caption)
                                .foregroundColor(.secondary)
                        }
                    }

                    Text("SMART on FHIR scaffolding is active. Backend OAuth/token exchange and vendor credentials should be configured server-side.")
                        .font(.caption2)
                        .foregroundColor(.secondary)
                }

                Section("Medication Logbook") {
                    Button {
                        showingLogbook = true
                    } label: {
                        Label("View Full Medication Log", systemImage: "list.bullet.rectangle")
                    }

                    if medicationStore.recentLogEntries.isEmpty {
                        Text("No medication logs yet.")
                            .foregroundColor(.secondary)
                    } else {
                        ForEach(Array(medicationStore.recentLogEntries.prefix(3))) { entry in
                            HStack {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(entry.medicationName)
                                        .font(.subheadline.weight(.semibold))
                                    Text(entry.scheduledTime.formatted(date: .abbreviated, time: .shortened))
                                        .font(.caption2)
                                        .foregroundColor(.secondary)
                                }
                                Spacer()
                                Label(entry.status.rawValue, systemImage: entry.status.icon)
                                    .font(.caption)
                                    .foregroundColor(entry.status.color)
                            }
                        }
                    }
                }

                Section("Weekly Adherence Challenge") {
                    let score = medicationStore.weeklyAdherenceScore()

                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            Text("Level \(score.level)")
                                .font(.headline)
                            Spacer()
                            Text("XP: \(score.totalXP)")
                                .font(.subheadline)
                                .foregroundColor(.secondary)
                        }

                        HStack(spacing: 12) {
                            adherenceStatPill(title: "Adherence", value: "\(score.adherencePercent)%", color: .green)
                            adherenceStatPill(title: "Streak", value: "\(score.streakDays) days", color: .orange)
                            adherenceStatPill(title: "Taken", value: "\(score.takenDoses)/\(max(score.expectedDoses, 0))", color: .blue)
                        }
                    }

                    ForEach(score.quests) { quest in
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Text(quest.title)
                                    .font(.subheadline.weight(.semibold))
                                Spacer()
                                Text("+\(quest.rewardXP) XP")
                                    .font(.caption2)
                                    .foregroundColor(.secondary)
                            }
                            Text(quest.subtitle)
                                .font(.caption)
                                .foregroundColor(.secondary)

                            ProgressView(value: quest.completionFraction)
                                .tint(quest.isCompleted ? .green : .blue)

                            Text("\(min(quest.progress, quest.target))/\(quest.target)")
                                .font(.caption2)
                                .foregroundColor(.secondary)
                        }
                        .padding(.vertical, 4)
                    }
                }

                Section("Account") {
                    HStack {
                        Text("User")
                        Spacer()
                        Text(authManager.currentUser?.displayName ?? "Not signed in")
                            .foregroundColor(.secondary)
                    }

                    if let email = authManager.currentUser?.email {
                        HStack {
                            Text("Email")
                            Spacer()
                            Text(email)
                                .foregroundColor(.secondary)
                        }
                    }

                    Button("Sign Out", role: .destructive) {
                        authManager.signOut()
                    }
                }

                Section("HealthKit") {
                    HStack {
                        Text("Status")
                        Spacer()
                        Text(healthKitManager.isAuthorized ? "Authorized" : "Not Authorized")
                            .foregroundColor(healthKitManager.isAuthorized ? .green : .secondary)
                    }

                    Button("Request HealthKit Access") {
                        Task {
                            await healthKitManager.requestAuthorization()
                        }
                    }
                    .disabled(!healthKitManager.isAvailable)
                }

                Section("More") {
                    NavigationLink("Settings") { SettingsView() }
                    NavigationLink("Interactions") { InteractionsView() }
                    NavigationLink("Backend Status") {
                        BackendStatusView(defaultProvider: selectedEHRProvider)
                    }
                }
            }
            .navigationTitle("Profile")
            .sheet(isPresented: $showingDiagnosisSheet) {
                DiagnosisCodeEditorSheet { entry in
                    medicationStore.addDiagnosisCode(entry)
                }
            }
            .sheet(isPresented: $showingLogbook) {
                NavigationStack {
                    MedicationLogbookView()
                }
            }
            .sheet(isPresented: $showingAddMedicationSheet) {
                MedicationEditorSheet(title: "Add Medication", initialMedication: nil) { medication in
                    medicationStore.addMedication(medication)
                }
            }
            .sheet(isPresented: $showingBackendStatusSheet) {
                NavigationStack {
                    BackendStatusView(defaultProvider: selectedEHRProvider)
                }
            }
            .alert("EHR Sync", isPresented: Binding(
                get: { syncMessage != nil },
                set: { newValue in if !newValue { syncMessage = nil } }
            )) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(syncMessage ?? "")
            }
        }
    }

    private var profileSafetyModel: SafetyStripModel {
        SafetyStripModel(
            majorIssues: majorInteractionCount,
            cautionIssues: cautionInteractionCount,
            nextDoseDue: nextDoseDueText,
            overdueReminders: overdueReminderCount
        )
    }

    private var majorInteractionCount: Int {
        allInteractions.reduce(into: 0) { count, interaction in
            if interaction.severity == .major || interaction.severity == .contraindicated {
                count += 1
            }
        }
    }

    private var cautionInteractionCount: Int {
        allInteractions.reduce(into: 0) { count, interaction in
            if interaction.severity == .moderate {
                count += 1
            }
        }
    }

    private var allInteractions: [DrugInteraction] {
        var collected: [DrugInteraction] = []
        for medication in medicationStore.medications {
            if let interactions = medication.interactions {
                collected.append(contentsOf: interactions)
            }
        }
        return collected
    }

    private var overdueReminderCount: Int {
        let now = Date()
        let calendar = Calendar.current
        return medicationStore.reminders.filter { reminder in
            guard reminder.isEnabled else { return false }
            let components = calendar.dateComponents([.hour, .minute], from: reminder.time)
            guard let scheduled = calendar.date(bySettingHour: components.hour ?? 0, minute: components.minute ?? 0, second: 0, of: now) else {
                return false
            }
            return scheduled < now
        }.count
    }

    private var nextDoseDueText: String {
        let allTimes = medicationStore.medications.flatMap(\.scheduledTimes)
        guard let soonest = allTimes.min() else { return "--" }
        return soonest.formatted(date: .omitted, time: .shortened)
    }

    private var lastSyncText: String {
        let latestSync = medicationStore.ehrConnections.compactMap(\.lastSyncAt).max()
        return latestSync?.formatted(date: .abbreviated, time: .shortened) ?? "Never"
    }

    private var profileInsights: [ProfileInsight] {
        var insights: [ProfileInsight] = []

        let medicationNames = medicationStore.activeMedications.map { $0.name.lowercased() }
        if medicationNames.contains(where: { $0.contains("levothyroxine") }) &&
            medicationNames.contains(where: { $0.contains("calcium") || $0.contains("iron") }) {
            insights.append(
                ProfileInsight(
                    level: .caution,
                    title: "Spacing reminder",
                    message: "Levothyroxine + calcium/iron: separate by 4 hours."
                )
            )
        }

        if medicationNames.contains(where: { $0.contains("warfarin") }) &&
            medicationNames.contains(where: { $0.contains("ibuprofen") || $0.contains("naproxen") || $0.contains("nsaid") }) {
            insights.append(
                ProfileInsight(
                    level: .major,
                    title: "Interaction found",
                    message: "Avoid warfarin + NSAIDs. Contact clinician/pharmacist."
                )
            )
        }

        if !medicationStore.activeMedications.isEmpty {
            insights.append(
                ProfileInsight(
                    level: .info,
                    title: "Coverage improved",
                    message: "Medication list updated. Run safety check to confirm."
                )
            )
        } else {
            insights.append(
                ProfileInsight(
                    level: .info,
                    title: "Add medications",
                    message: "Add medications to improve interaction and adherence coverage."
                )
            )
        }

        return insights
    }

    private func adherenceStatPill(title: String, value: String, color: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(value)
                .font(.subheadline.weight(.semibold))
                .foregroundColor(color)
            Text(title)
                .font(.caption2)
                .foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(8)
        .background(Color(.secondarySystemBackground))
        .cornerRadius(8)
    }

    @MainActor
    private func toggleEHRConnection(currentConnection: EHRSyncConnection) async {
        isEHRBusy = true
        defer { isEHRBusy = false }

        if currentConnection.isConnected {
            medicationStore.setEHRConnection(provider: selectedEHRProvider, isConnected: false)
            syncMessage = "\(selectedEHRProvider.rawValue) disconnected."
            return
        }

        do {
            let session = try await medicationStore.connectEHR(provider: selectedEHRProvider)
            if session.authorized {
                let patientName = session.patientDisplayName ?? "patient"
                syncMessage = "\(selectedEHRProvider.rawValue) connected for \(patientName)."
            } else {
                syncMessage = "Could not authorize \(selectedEHRProvider.rawValue)."
            }
        } catch {
            syncMessage = "Connection failed: \(error.localizedDescription)"
        }
    }

    @MainActor
    private func runEHRSync() async {
        isEHRBusy = true
        defer { isEHRBusy = false }

        do {
            let added = try await medicationStore.syncDiagnosesFromEHR(provider: selectedEHRProvider)
            syncMessage = added > 0
                ? "Imported \(added) new diagnosis code(s) from \(selectedEHRProvider.rawValue)."
                : "No new diagnosis codes found from \(selectedEHRProvider.rawValue)."
        } catch {
            syncMessage = "Sync failed: \(error.localizedDescription)"
        }
    }

    private struct ProfileInsight: Identifiable {
        let id = UUID()
        let level: SafetyLevel
        let title: String
        let message: String
    }
}

// MARK: - Backend Status

struct BackendStatusView: View {
    @State private var selectedProvider: EHRProvider
    @State private var isRunningChecks = false
    @State private var lastRunAt: Date?
    @State private var errorMessage: String?
    @State private var copiedMessage: String?

    @State private var healthSnapshot: BackendHealthSnapshot?
    @State private var kbStatus: KnowledgeBaseStatusSnapshot?
    @State private var ehrSession: EHRConnectionSession?
    @State private var ehrConditions: [FHIRConditionResource]?
    @State private var modelGatewayHealth: FoundationModelGatewayHealth?
    @State private var modelGatewayQuery: FoundationModelGatewayQueryResponse?

    private let apiService = APIService.shared
    private let foundationModelService = FoundationModelService()

    init(defaultProvider: EHRProvider = .epic) {
        _selectedProvider = State(initialValue: defaultProvider)
    }

    var body: some View {
        Form {
            Section("Diagnostics") {
                Picker("EHR Provider", selection: $selectedProvider) {
                    ForEach(EHRProvider.allCases) { provider in
                        Text(provider.rawValue).tag(provider)
                    }
                }

                Button {
                    Task { await runChecks() }
                } label: {
                    HStack {
                        Text("Run Backend Smoke Test")
                        Spacer()
                        if isRunningChecks {
                            ProgressView()
                        }
                    }
                }
                .disabled(isRunningChecks)

                if let lastRunAt {
                    HStack {
                        Text("Last Run")
                        Spacer()
                        Text(lastRunAt.formatted(date: .abbreviated, time: .standard))
                            .foregroundColor(.secondary)
                    }
                }

                if let errorMessage {
                    Text(errorMessage)
                        .font(.caption)
                        .foregroundColor(.red)
                }

                if let copiedMessage {
                    Text(copiedMessage)
                        .font(.caption2)
                        .foregroundColor(.green)
                }

                Text("This runs: /health, /api/v1/kb/status, EHR connect, EHR conditions, model gateway health, and model query.")
                    .font(.caption2)
                    .foregroundColor(.secondary)
            }

            Section("Backend /health") {
                let json = healthSnapshot.map(prettyJSON)
                statusRow(state: healthState, json: json, label: "Backend /health")
                if let json {
                    jsonBlock(json)
                } else {
                    Text("No response yet.")
                        .foregroundColor(.secondary)
                }
            }

            Section("Knowledge Base /status") {
                let json = kbStatus.map(prettyJSON)
                statusRow(state: kbState, json: json, label: "Knowledge Base /status")
                if let json {
                    jsonBlock(json)
                } else {
                    Text("No response yet.")
                        .foregroundColor(.secondary)
                }
            }

            Section("EHR /connect") {
                let json = ehrSession.map(prettyJSON)
                statusRow(state: ehrConnectState, json: json, label: "EHR /connect")
                if let json {
                    jsonBlock(json)
                } else {
                    Text("No response yet.")
                        .foregroundColor(.secondary)
                }
            }

            Section("EHR /conditions") {
                let json = ehrConditions.map(prettyJSON)
                statusRow(state: ehrConditionsState, json: json, label: "EHR /conditions")
                if let json {
                    jsonBlock(json)
                } else {
                    Text("No response yet.")
                        .foregroundColor(.secondary)
                }
            }

            Section("Model Gateway /health") {
                let json = modelGatewayHealth.map(prettyJSON)
                statusRow(state: modelHealthState, json: json, label: "Model Gateway /health")
                if let json {
                    jsonBlock(json)
                } else {
                    Text("No response yet.")
                        .foregroundColor(.secondary)
                }
            }

            Section("Model Gateway /query") {
                let json = modelGatewayQuery.map(prettyJSON)
                statusRow(state: modelQueryState, json: json, label: "Model Gateway /query")
                if let json {
                    jsonBlock(json)
                } else {
                    Text("No response yet.")
                        .foregroundColor(.secondary)
                }
            }
        }
        .navigationTitle("Backend Status")
        .task {
            guard healthSnapshot == nil else { return }
            await runChecks()
        }
    }

    @MainActor
    private func runChecks() async {
        isRunningChecks = true
        errorMessage = nil
        defer { isRunningChecks = false }

        do {
            let health = try await apiService.backendHealthSnapshot()
            let knowledgeBase = try await apiService.backendKnowledgeBaseStatus()
            let session = try await apiService.backendEHRConnect(
                provider: selectedProvider,
                userID: "ios-diagnostics-user"
            )
            let patientID = session.patientID ?? "local-patient-\(selectedProvider.apiSlug)"
            let conditions = try await apiService.backendEHRConditions(
                provider: selectedProvider,
                patientID: patientID
            )
            let modelHealth = try await foundationModelService.healthStatus()
            let modelQuery = try await foundationModelService.sendPrompt(
                "test model bridge",
                context: ["source": "ios_backend_status"]
            )

            healthSnapshot = health
            kbStatus = knowledgeBase
            ehrSession = session
            ehrConditions = conditions
            modelGatewayHealth = modelHealth
            modelGatewayQuery = modelQuery
            lastRunAt = Date()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func statusRow(state: CheckState, json: String?, label: String) -> some View {
        HStack(spacing: 8) {
            statusBadge(state)
            Text(state.subtitle)
                .font(.caption2)
                .foregroundColor(.secondary)
            Spacer()
            Button {
                if let json {
                    copyJSON(json, label: label)
                }
            } label: {
                Label("Copy JSON", systemImage: "doc.on.doc")
                    .font(.caption)
            }
            .buttonStyle(.borderless)
            .disabled(json == nil)
        }
    }

    private func statusBadge(_ state: CheckState) -> some View {
        Text(state.title)
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(state.color.opacity(0.16))
            .foregroundColor(state.color)
            .clipShape(Capsule())
    }

    private func copyJSON(_ json: String, label: String) {
#if canImport(UIKit)
        UIPasteboard.general.string = json
#endif
        let message = "Copied \(label)."
        copiedMessage = message
        Task {
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            await MainActor.run {
                if copiedMessage == message {
                    copiedMessage = nil
                }
            }
        }
    }

    private func jsonBlock(_ value: String) -> some View {
        ScrollView(.horizontal, showsIndicators: true) {
            Text(value)
                .font(.system(.caption, design: .monospaced))
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func prettyJSON<T: Encodable>(_ value: T) -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        encoder.dateEncodingStrategy = .custom { date, encoder in
            var container = encoder.singleValueContainer()
            try container.encode(Self.isoFormatter.string(from: date))
        }

        guard
            let data = try? encoder.encode(value),
            let text = String(data: data, encoding: .utf8)
        else {
            return "Failed to render JSON."
        }
        return text
    }

    private var healthState: CheckState {
        guard let healthSnapshot else { return .idle }
        return healthSnapshot.status.lowercased() == "healthy"
            ? .success("Healthy")
            : .failure("Unhealthy")
    }

    private var ehrConnectState: CheckState {
        guard let ehrSession else { return .idle }
        return ehrSession.authorized ? .success("Authorized") : .failure("Denied")
    }

    private var kbState: CheckState {
        guard let kbStatus else { return .idle }
        if kbStatus.ready {
            return .success("Ready")
        }
        return .failure("Not Ready")
    }

    private var ehrConditionsState: CheckState {
        guard let ehrConditions else { return .idle }
        if ehrConditions.isEmpty {
            return .warning("No Conditions")
        }
        return .success("\(ehrConditions.count) Loaded")
    }

    private var modelHealthState: CheckState {
        guard let modelGatewayHealth else { return .idle }
        if modelGatewayHealth.modelGateway.ready {
            return .success("Ready")
        }
        if modelGatewayHealth.modelGateway.enabled {
            return .failure("Unavailable")
        }
        return .warning("Disabled")
    }

    private var modelQueryState: CheckState {
        guard let modelGatewayQuery else { return .idle }
        if modelGatewayQuery.usedGateway {
            return .success("Gateway")
        }
        if modelGatewayQuery.source.lowercased().contains("fallback") {
            return .warning("Fallback")
        }
        return .failure("No Runtime")
    }

    private enum CheckState {
        case idle
        case success(String)
        case warning(String)
        case failure(String)

        var title: String {
            switch self {
            case .idle:
                return "IDLE"
            case .success(let title), .warning(let title), .failure(let title):
                return title.uppercased()
            }
        }

        var subtitle: String {
            switch self {
            case .idle:
                return "Run diagnostics to populate this check."
            case .success:
                return "Response looks healthy."
            case .warning:
                return "Response is valid with non-blocking caveats."
            case .failure:
                return "Response indicates an unavailable or failed path."
            }
        }

        var color: Color {
            switch self {
            case .idle:
                return .secondary
            case .success:
                return .green
            case .warning:
                return .orange
            case .failure:
                return .red
            }
        }
    }

    private static let isoFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()
}

// MARK: - Settings

struct SettingsView: View {
    @AppStorage("appearanceMode") private var appearanceMode: AppearanceMode = .system
    @EnvironmentObject private var voiceAssistant: VoiceAssistantManager
    @EnvironmentObject private var notificationManager: NotificationManager

    var body: some View {
        Form {
            Section("Appearance") {
                Picker("Mode", selection: $appearanceMode) {
                    ForEach(AppearanceMode.allCases) { mode in
                        Text(mode.displayName).tag(mode)
                    }
                }
            }

            Section("Voice AI") {
                Picker("Speech-to-Text", selection: $voiceAssistant.transcriptionProvider) {
                    ForEach(VoiceAssistantManager.SpeechProvider.allCases) { provider in
                        Text(provider.displayName).tag(provider)
                    }
                }

                Picker("Text-to-Speech", selection: $voiceAssistant.synthesisProvider) {
                    ForEach(VoiceAssistantManager.SpeechProvider.allCases) { provider in
                        Text(provider.displayName).tag(provider)
                    }
                }

                Text("EVE orchestration drives assistant safety. Voice output here remains user-selectable and independent.")
                    .font(.caption2)
                    .foregroundColor(.secondary)

                if voiceAssistant.isDeveloperVoiceLocked {
                    Text("Developer simulator mode keeps EVE as the active voice for testing.")
                        .font(.caption2)
                        .foregroundColor(.secondary)
                }
            }

            Section("Male Voices") {
                ForEach(VoiceAssistantManager.VoiceProfile.maleVoices) { profile in
                    voiceProfileRow(profile)
                }
            }

            Section("Female Voices") {
                ForEach(VoiceAssistantManager.VoiceProfile.femaleVoices) { profile in
                    voiceProfileRow(profile)
                }
            }

            Section("Classic") {
                ForEach(VoiceAssistantManager.VoiceProfile.classicVoices) { profile in
                    voiceProfileRow(profile)
                }
            }

            Section("Notifications") {
                HStack {
                    Text("Authorization")
                    Spacer()
                    Text(notificationManager.isAuthorized ? "Enabled" : "Disabled")
                        .foregroundColor(notificationManager.isAuthorized ? .green : .secondary)
                }

                Button("Request Permission") {
                    Task {
                        await notificationManager.requestAuthorization()
                    }
                }
            }
        }
        .navigationTitle("Settings")
    }

    private func voiceProfileRow(_ profile: VoiceAssistantManager.VoiceProfile) -> some View {
        Button {
            voiceAssistant.selectedVoiceProfile = profile
        } label: {
            HStack {
                Text(profile.displayName)
                Spacer()
                if voiceAssistant.effectiveVoiceProfile == profile {
                    Image(systemName: "checkmark.circle.fill")
                        .foregroundColor(.blue)
                } else {
                    Image(systemName: "circle")
                        .foregroundColor(.secondary.opacity(0.5))
                }
            }
        }
        .buttonStyle(.plain)
        .disabled(voiceAssistant.isDeveloperVoiceLocked && profile != .eve)
    }
}

// MARK: - Interactions

struct InteractionsView: View {
    @EnvironmentObject private var medicationStore: MedicationStore
    @State private var matrixSnapshot: InteractionMatrixSnapshot?
    @State private var isLoadingMatrix = false
    @State private var matrixErrorMessage: String?
    @State private var includeExternalSources = false

    private let apiService = APIService.shared

    private var localInteractions: [DrugInteraction] {
        medicationStore.medications
            .compactMap(\.interactions)
            .flatMap { $0 }
    }

    private var activeMedicationNames: [String] {
        var seen = Set<String>()
        return medicationStore.activeMedications.compactMap { medication in
            let trimmed = medication.name.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return nil }
            let key = trimmed.lowercased()
            guard seen.insert(key).inserted else { return nil }
            return trimmed
        }
    }

    private var matrixInteractions: [MatrixInteractionRow] {
        guard let matrixSnapshot else { return [] }
        var rows: [MatrixInteractionRow] = []
        var seenPairs = Set<String>()

        for (drugA, neighbors) in matrixSnapshot.matrix {
            for (drugB, edge) in neighbors {
                let pairKey = [drugA.lowercased(), drugB.lowercased()]
                    .sorted()
                    .joined(separator: "|")
                guard seenPairs.insert(pairKey).inserted else { continue }

                rows.append(
                    MatrixInteractionRow(
                        drugA: drugA,
                        drugB: drugB,
                        severity: edge.severity ?? "unknown",
                        description: edge.description ?? "Potential interaction detected.",
                        source: edge.source ?? "kb_sqlite"
                    )
                )
            }
        }

        return rows.sorted { lhs, rhs in
            if severityRank(lhs.severity) != severityRank(rhs.severity) {
                return severityRank(lhs.severity) < severityRank(rhs.severity)
            }
            return lhs.title < rhs.title
        }
    }

    var body: some View {
        List {
            Section("Backend Interaction Matrix") {
                Toggle("Include External Sources", isOn: $includeExternalSources)

                Button {
                    Task { await refreshMatrix() }
                } label: {
                    HStack {
                        Text("Refresh Matrix")
                        Spacer()
                        if isLoadingMatrix {
                            ProgressView()
                        }
                    }
                }
                .disabled(isLoadingMatrix)

                if let matrixErrorMessage {
                    Text(matrixErrorMessage)
                        .font(.caption)
                        .foregroundColor(.red)
                }

                if activeMedicationNames.count < 2 {
                    Text("Add at least two active medications to generate a matrix.")
                        .foregroundColor(.secondary)
                } else if isLoadingMatrix && matrixSnapshot == nil {
                    HStack {
                        ProgressView()
                        Text("Loading matrix...")
                            .foregroundColor(.secondary)
                    }
                } else if matrixInteractions.isEmpty {
                    Text("No interactions returned by backend matrix.")
                        .foregroundColor(.secondary)
                } else {
                    ForEach(matrixInteractions) { row in
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Image(systemName: row.severityIcon)
                                    .foregroundColor(row.severityColor)
                                Text(row.title)
                                    .font(.subheadline.weight(.semibold))
                                Spacer()
                                Text(row.severityDisplay)
                                    .font(.caption2.weight(.semibold))
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(row.severityColor.opacity(0.16))
                                    .foregroundColor(row.severityColor)
                                    .clipShape(Capsule())
                            }
                            Text(row.description)
                                .font(.caption)
                                .foregroundColor(.secondary)
                            Text("Source: \(row.source)")
                                .font(.caption2)
                                .foregroundColor(.secondary)
                        }
                        .padding(.vertical, 4)
                    }
                }
            }

            Section("Local Stored Interactions") {
                if localInteractions.isEmpty {
                    Text("No local interactions recorded yet.")
                        .foregroundColor(.secondary)
                } else {
                    ForEach(localInteractions) { interaction in
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Image(systemName: interaction.severity.icon)
                                    .foregroundColor(interaction.severity.color)
                                Text("\(interaction.drug1Name) + \(interaction.drug2Name)")
                                    .font(.subheadline.weight(.semibold))
                            }
                            Text(interaction.description)
                                .font(.caption)
                                .foregroundColor(.secondary)
                        }
                        .padding(.vertical, 4)
                    }
                }
            }
        }
        .navigationTitle("Interactions")
        .task {
            await refreshMatrix()
        }
        .onChange(of: medicationStore.medications) { _, _ in
            Task { await refreshMatrix() }
        }
        .onChange(of: includeExternalSources) { _, _ in
            Task { await refreshMatrix() }
        }
    }

    @MainActor
    private func refreshMatrix() async {
        let medications = activeMedicationNames
        guard medications.count >= 2 else {
            matrixSnapshot = nil
            matrixErrorMessage = nil
            return
        }

        isLoadingMatrix = true
        matrixErrorMessage = nil
        defer { isLoadingMatrix = false }

        do {
            matrixSnapshot = try await apiService.backendInteractionMatrix(
                medications: medications,
                includeExternal: includeExternalSources
            )
        } catch {
            matrixErrorMessage = error.localizedDescription
        }
    }

    private func severityRank(_ severity: String) -> Int {
        switch severity.lowercased() {
        case "contraindicated": return 0
        case "major": return 1
        case "moderate": return 2
        case "minor": return 3
        default: return 4
        }
    }

    private struct MatrixInteractionRow: Identifiable {
        let drugA: String
        let drugB: String
        let severity: String
        let description: String
        let source: String

        var id: String {
            [drugA.lowercased(), drugB.lowercased()].sorted().joined(separator: "|")
        }

        var title: String {
            "\(drugA) + \(drugB)"
        }

        var severityDisplay: String {
            severity.uppercased()
        }

        var severityColor: Color {
            switch severity.lowercased() {
            case "contraindicated", "major":
                return .red
            case "moderate":
                return .orange
            case "minor":
                return .yellow
            default:
                return .secondary
            }
        }

        var severityIcon: String {
            switch severity.lowercased() {
            case "contraindicated":
                return "xmark.octagon.fill"
            case "major":
                return "exclamationmark.triangle.fill"
            case "moderate":
                return "exclamationmark.circle.fill"
            case "minor":
                return "info.circle.fill"
            default:
                return "questionmark.circle.fill"
            }
        }
    }
}

// MARK: - Medication Details

struct MedicationDetailView: View {
    let medicationID: UUID

    @EnvironmentObject private var medicationStore: MedicationStore
    @State private var showingEditSheet = false
    @State private var trialsSnapshot: DrugTrialsSnapshot?
    @State private var isLoadingTrials = false
    @State private var trialsErrorMessage: String?

    private let apiService = APIService.shared

    private var medication: Medication? {
        medicationStore.medication(with: medicationID)
    }

    var body: some View {
        Group {
            if let medication {
                Form {
                    Section("Medication") {
                        DetailField(label: "Name", value: medication.name)
                        DetailField(label: "Dose", value: medication.formattedDosage)
                        DetailField(label: "Frequency", value: medication.frequency.rawValue)
                        DetailField(label: "Route", value: medication.route.rawValue)
                    }

                    Section("Clinical Trials") {
                        Button {
                            Task { await loadTrials(for: medication.name) }
                        } label: {
                            HStack {
                                Text("Refresh Trial Data")
                                Spacer()
                                if isLoadingTrials {
                                    ProgressView()
                                }
                            }
                        }
                        .disabled(isLoadingTrials)

                        if let trialsErrorMessage {
                            Text(trialsErrorMessage)
                                .font(.caption)
                                .foregroundColor(.red)
                        }

                        if let trialsSnapshot {
                            if trialsSnapshot.results.isEmpty {
                                Text("No trials returned for this medication.")
                                    .foregroundColor(.secondary)
                            } else {
                                ForEach(Array(trialsSnapshot.results.prefix(5))) { trial in
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(trial.title ?? "Untitled Trial")
                                            .font(.subheadline.weight(.semibold))

                                        HStack(spacing: 8) {
                                            if let status = trial.overallStatus, !status.isEmpty {
                                                Text(status)
                                                    .font(.caption2)
                                                    .padding(.horizontal, 8)
                                                    .padding(.vertical, 3)
                                                    .background(Color(.secondarySystemBackground))
                                                    .cornerRadius(6)
                                            }
                                            if let phase = trial.phase, !phase.isEmpty {
                                                Text(phase)
                                                    .font(.caption2)
                                                    .padding(.horizontal, 8)
                                                    .padding(.vertical, 3)
                                                    .background(Color(.secondarySystemBackground))
                                                    .cornerRadius(6)
                                            }
                                        }

                                        if let nctID = trial.nctID, !nctID.isEmpty {
                                            Text(nctID)
                                                .font(.caption2)
                                                .foregroundColor(.secondary)
                                        }
                                    }
                                    .padding(.vertical, 4)
                                }
                            }
                        } else if isLoadingTrials {
                            HStack {
                                ProgressView()
                                Text("Loading trial data...")
                                    .foregroundColor(.secondary)
                            }
                        } else {
                            Text("No trial data loaded yet.")
                                .foregroundColor(.secondary)
                        }
                    }

                    Section("Schedule") {
                        if medication.scheduledTimes.isEmpty {
                            Text("No scheduled times")
                                .foregroundColor(.secondary)
                        } else {
                            ForEach(medication.scheduledTimes, id: \.self) { time in
                                Text(time.formatted(date: .omitted, time: .shortened))
                            }
                        }
                    }

                    Section("Status") {
                        HStack {
                            Text("Active")
                            Spacer()
                            Image(systemName: medication.isActive ? "checkmark.circle.fill" : "xmark.circle.fill")
                                .foregroundColor(medication.isActive ? .green : .gray)
                        }
                    }

                    Section("Log Dose") {
                        HStack(spacing: 12) {
                            Button {
                                medicationStore.logMedicationIntake(
                                    medicationId: medication.id,
                                    scheduledTime: Date(),
                                    status: .taken,
                                    actualTime: Date(),
                                    notes: "Logged from medication detail."
                                )
                            } label: {
                                Label("Taken", systemImage: "checkmark.circle.fill")
                                    .frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.borderedProminent)
                            .tint(.green)

                            Button {
                                medicationStore.logMedicationIntake(
                                    medicationId: medication.id,
                                    scheduledTime: Date(),
                                    status: .skipped,
                                    actualTime: nil,
                                    notes: "Marked as skipped."
                                )
                            } label: {
                                Label("Skipped", systemImage: "arrow.right.circle.fill")
                                    .frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)
                        }

                        Button {
                            medicationStore.logMedicationIntake(
                                medicationId: medication.id,
                                scheduledTime: Date(),
                                status: .missed,
                                actualTime: nil,
                                notes: "Marked as missed."
                            )
                        } label: {
                            Label("Mark Missed", systemImage: "xmark.circle.fill")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .tint(.red)
                    }

                    Section("Recent Logs") {
                        let logs = medicationStore.recentLogEntries
                            .filter { $0.medicationId == medication.id }
                            .prefix(6)

                        if logs.isEmpty {
                            Text("No logs recorded yet.")
                                .foregroundColor(.secondary)
                        } else {
                            ForEach(Array(logs)) { log in
                                HStack {
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(log.status.rawValue)
                                            .font(.subheadline.weight(.semibold))
                                        Text(log.scheduledTime.formatted(date: .abbreviated, time: .shortened))
                                            .font(.caption2)
                                            .foregroundColor(.secondary)
                                    }
                                    Spacer()
                                    Image(systemName: log.status.icon)
                                        .foregroundColor(log.status.color)
                                }
                            }
                        }
                    }
                }
                .navigationTitle(medication.name)
                .toolbar {
                    ToolbarItem(placement: .navigationBarTrailing) {
                        Button("Edit") {
                            showingEditSheet = true
                        }
                    }
                }
                .sheet(isPresented: $showingEditSheet) {
                    MedicationEditorSheet(title: "Edit Medication", initialMedication: medication) { updated in
                        medicationStore.updateMedication(updated)
                    }
                }
                .task(id: medication.name) {
                    await loadTrials(for: medication.name)
                }
            } else {
                VStack(spacing: 12) {
                    Image(systemName: "pills")
                        .font(.system(size: 42))
                        .foregroundColor(.secondary)
                    Text("Medication not found")
                        .font(.headline)
                        .foregroundColor(.secondary)
                }
            }
        }
    }

    @MainActor
    private func loadTrials(for medicationName: String) async {
        let trimmed = medicationName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }

        isLoadingTrials = true
        trialsErrorMessage = nil
        defer { isLoadingTrials = false }

        do {
            trialsSnapshot = try await apiService.backendDrugTrials(drugName: trimmed, limit: 5)
        } catch {
            trialsErrorMessage = error.localizedDescription
        }
    }
}

// MARK: - Shared Rows / Cards

private struct DashboardStatCard: View {
    let title: String
    let value: String
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(value)
                .font(.title2.bold())
                .foregroundColor(color)
            Text(title)
                .font(.caption)
                .foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .background(Color(.secondarySystemBackground))
        .cornerRadius(12)
    }
}

private struct EmptyStateCard: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundColor(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding()
            .background(Color(.secondarySystemBackground))
            .cornerRadius(10)
    }
}

private struct MedicationRow: View {
    let medication: Medication

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(medication.name)
                    .font(.subheadline.weight(.semibold))
                Text("\(medication.formattedDosage) • \(medication.frequency.rawValue)")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
            Spacer()
            Image(systemName: medication.route.icon)
                .foregroundColor(.blue)
        }
    }
}

private struct ReminderRow: View {
    let reminder: MedicationReminder
    @EnvironmentObject private var medicationStore: MedicationStore

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(medicationStore.medication(with: reminder.medicationId)?.name ?? "Medication")
                    .font(.subheadline.weight(.semibold))
                Text(reminder.time.formatted(date: .omitted, time: .shortened))
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
            Spacer()
            Text(reminder.repeatInterval.rawValue)
                .font(.caption2)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(Color.green.opacity(0.12))
                .cornerRadius(8)
        }
    }
}

private struct DetailField: View {
    let label: String
    let value: String

    var body: some View {
        HStack {
            Text(label)
            Spacer()
            Text(value)
                .foregroundColor(.secondary)
        }
    }
}

// MARK: - Editor Sheets

private enum MedicationNameType: String, CaseIterable, Identifiable {
    case unknown = "Unknown"
    case generic = "Generic"
    case brand = "Brand"

    var id: String { rawValue }
}

private enum ReminderTimingPreset: String, CaseIterable, Identifiable {
    case custom = "Custom"
    case morning = "Morning"
    case noon = "Noon"
    case evening = "Evening"
    case bedtime = "Bedtime"

    var id: String { rawValue }

    var timeComponents: DateComponents? {
        switch self {
        case .custom:
            return nil
        case .morning:
            return DateComponents(hour: 8, minute: 0)
        case .noon:
            return DateComponents(hour: 12, minute: 0)
        case .evening:
            return DateComponents(hour: 18, minute: 0)
        case .bedtime:
            return DateComponents(hour: 21, minute: 0)
        }
    }
}

private struct PharmacyMedicationAutofill {
    var name: String?
    var genericName: String?
    var nameType: MedicationNameType?
    var dosage: String?
    var dosageUnit: DosageUnit?
    var frequency: MedicationFrequency?
    var route: AdministrationRoute?
    var reminderTime: Date?

    var isMeaningful: Bool {
        name != nil ||
        genericName != nil ||
        dosage != nil ||
        dosageUnit != nil ||
        frequency != nil ||
        route != nil ||
        reminderTime != nil
    }
}

private extension MedicationReminder.RepeatInterval {
    var isIntervalBased: Bool {
        switch self {
        case .every4Hours, .every6Hours, .every8Hours, .every12Hours:
            return true
        default:
            return false
        }
    }
}

private struct MedicationEditorSheet: View {
    let title: String
    let initialMedication: Medication?
    let onSave: (Medication) -> Void

    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var genericName = ""
    @State private var medicationNameType: MedicationNameType = .unknown
    @State private var dosage = ""
    @State private var dosageUnit: DosageUnit = .mg
    @State private var frequency: MedicationFrequency = .daily
    @State private var route: AdministrationRoute = .oral
    @State private var scheduledTime = Date()
    @State private var reminderTimingPreset: ReminderTimingPreset = .custom
    @State private var showingDocumentScanner = false
    @State private var showingDocumentScanError = false
    @State private var documentScanErrorMessage = "Unable to scan pharmacy instructions."
    @State private var documentScanSummaryMessage: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("Quick Fill") {
                    Button {
                        startDocumentScanner()
                    } label: {
                        Label("Scan Pharmacy Instruction Sheet", systemImage: "doc.text.viewfinder")
                    }

                    if let documentScanSummaryMessage {
                        Text(documentScanSummaryMessage)
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }
                }

                Section("Medication") {
                    TextField("Name", text: $name)
                    TextField("Generic Name (optional)", text: $genericName)

                    Picker("Type", selection: $medicationNameType) {
                        ForEach(MedicationNameType.allCases) { nameType in
                            Text(nameType.rawValue).tag(nameType)
                        }
                    }
                    .pickerStyle(.segmented)

                    TextField("Dosage", text: $dosage)
                        .keyboardType(.decimalPad)

                    Picker("Unit", selection: $dosageUnit) {
                        ForEach(DosageUnit.allCases, id: \.self) { unit in
                            Text(unit.displayName).tag(unit)
                        }
                    }
                }

                Section("Schedule") {
                    Picker("Frequency", selection: $frequency) {
                        ForEach(MedicationFrequency.allCases, id: \.self) { option in
                            Text(option.rawValue).tag(option)
                        }
                    }

                    Picker("Route", selection: $route) {
                        ForEach(AdministrationRoute.allCases, id: \.self) { option in
                            Text(option.rawValue).tag(option)
                        }
                    }

                    Picker("Typical Time", selection: $reminderTimingPreset) {
                        ForEach(ReminderTimingPreset.allCases) { preset in
                            Text(preset.rawValue).tag(preset)
                        }
                    }

                    DatePicker("Reminder Time", selection: $scheduledTime, displayedComponents: .hourAndMinute)
                }
            }
            .navigationTitle(title)
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("Cancel") {
                        dismiss()
                    }
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Save") {
                        onSave(buildMedication())
                        dismiss()
                    }
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || dosage.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .onAppear {
                populateIfNeeded()
            }
            .onChange(of: reminderTimingPreset) { _, newPreset in
                applyTimingPreset(newPreset)
            }
#if canImport(VisionKit) && canImport(Vision)
            .sheet(isPresented: $showingDocumentScanner) {
                PharmacyDocumentScannerSheet(
                    onAutofillParsed: { autofill in
                        applyAutofill(autofill)
                    },
                    onFailure: { message in
                        documentScanErrorMessage = message
                        showingDocumentScanError = true
                    }
                )
            }
#endif
            .alert("Document Scan", isPresented: $showingDocumentScanError) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(documentScanErrorMessage)
            }
        }
    }

    private func populateIfNeeded() {
        guard let initialMedication else { return }
        name = initialMedication.name
        genericName = initialMedication.genericName
        if !initialMedication.brandNames.isEmpty {
            medicationNameType = .brand
        } else if !initialMedication.genericName.isEmpty {
            medicationNameType = .generic
        } else {
            medicationNameType = .unknown
        }
        dosage = initialMedication.dosage
        dosageUnit = initialMedication.dosageUnit
        frequency = initialMedication.frequency
        route = initialMedication.route
        scheduledTime = initialMedication.scheduledTimes.first ?? Date()
        reminderTimingPreset = inferredTimingPreset(from: scheduledTime)
    }

    private func startDocumentScanner() {
#if canImport(VisionKit) && canImport(Vision)
        if VNDocumentCameraViewController.isSupported {
            showingDocumentScanner = true
        } else {
            documentScanErrorMessage = "Document scanning is not supported on this device."
            showingDocumentScanError = true
        }
#else
        documentScanErrorMessage = "Document scanning is unavailable on this device."
        showingDocumentScanError = true
#endif
    }

    private func applyTimingPreset(_ preset: ReminderTimingPreset) {
        guard let components = preset.timeComponents else { return }
        scheduledTime = Calendar.current.date(
            bySettingHour: components.hour ?? 9,
            minute: components.minute ?? 0,
            second: 0,
            of: Date()
        ) ?? scheduledTime
    }

    private func inferredTimingPreset(from date: Date) -> ReminderTimingPreset {
        let hour = Calendar.current.component(.hour, from: date)
        switch hour {
        case 5..<11:
            return .morning
        case 11..<15:
            return .noon
        case 15..<21:
            return .evening
        case 21...23, 0..<5:
            return .bedtime
        default:
            return .custom
        }
    }

    private func applyAutofill(_ autofill: PharmacyMedicationAutofill) {
        if let autofillName = autofill.name, !autofillName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            name = autofillName.trimmingCharacters(in: .whitespacesAndNewlines)
        }

        if let autofillGenericName = autofill.genericName,
           !autofillGenericName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            genericName = autofillGenericName.trimmingCharacters(in: .whitespacesAndNewlines)
        }

        if let autofillNameType = autofill.nameType {
            medicationNameType = autofillNameType
        }

        if let autofillDosage = autofill.dosage,
           !autofillDosage.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            dosage = autofillDosage.trimmingCharacters(in: .whitespacesAndNewlines)
        }

        if let autofillUnit = autofill.dosageUnit {
            dosageUnit = autofillUnit
        }

        if let autofillFrequency = autofill.frequency {
            frequency = autofillFrequency
        }

        if let autofillRoute = autofill.route {
            route = autofillRoute
        }

        if let autofillReminderTime = autofill.reminderTime {
            scheduledTime = autofillReminderTime
            reminderTimingPreset = inferredTimingPreset(from: autofillReminderTime)
        }

        documentScanSummaryMessage = "Autofilled from pharmacy instructions. Please review before saving."
    }

    private func buildMedication() -> Medication {
        let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedGenericName = genericName.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedDosage = dosage.trimmingCharacters(in: .whitespacesAndNewlines)

        var medication = initialMedication ?? Medication(
            name: trimmedName,
            dosage: trimmedDosage,
            dosageUnit: dosageUnit,
            frequency: frequency,
            route: route,
            scheduledTimes: [scheduledTime]
        )

        medication.name = trimmedName
        medication.genericName = trimmedGenericName
        medication.dosage = trimmedDosage
        medication.dosageUnit = dosageUnit
        medication.frequency = frequency
        medication.route = route
        medication.scheduledTimes = [scheduledTime]
        switch medicationNameType {
        case .generic:
            medication.brandNames = []
            if medication.genericName.isEmpty {
                medication.genericName = trimmedName
            }
        case .brand:
            medication.brandNames = trimmedName.isEmpty ? [] : [trimmedName]
        case .unknown:
            if !medication.genericName.isEmpty {
                medication.brandNames = []
            }
        }
        medication.updatedAt = Date()
        return medication
    }
}

private enum PharmacyDocumentParser {
    static func parse(text: String, referenceDate: Date = Date()) -> PharmacyMedicationAutofill {
        let lines = text
            .components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        let fullText = lines.joined(separator: "\n")
        let lowerText = fullText.lowercased()

        var autofill = PharmacyMedicationAutofill()
        autofill.name = extractNamedField(from: lines, prefixes: ["medication", "drug", "rx", "prescription"])
        autofill.genericName = extractNamedField(from: lines, prefixes: ["generic", "generic name"])

        if lowerText.contains("generic for") {
            autofill.nameType = .generic
            if autofill.genericName == nil, let existingName = autofill.name {
                autofill.genericName = existingName
            }
        } else if lowerText.contains("brand name") || lowerText.contains("dispense as written") {
            autofill.nameType = .brand
        }

        if let doseMatch = extractDose(from: fullText) {
            autofill.dosage = doseMatch.value
            autofill.dosageUnit = doseMatch.unit
            if autofill.name == nil, let doseLine = lines.first(where: { $0.localizedCaseInsensitiveContains(doseMatch.rawToken) }) {
                let cleaned = doseLine.replacingOccurrences(of: doseMatch.rawToken, with: "", options: .caseInsensitive)
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                if !cleaned.isEmpty {
                    autofill.name = stripInstructionPrefix(from: cleaned)
                }
            }
        }

        if autofill.name == nil {
            autofill.name = fallbackMedicationName(from: lines)
        }

        autofill.frequency = parseFrequency(from: lowerText)
        autofill.route = parseRoute(from: lowerText)
        autofill.reminderTime = parseReminderTime(from: lowerText, referenceDate: referenceDate)

        return autofill
    }

    private static func extractNamedField(from lines: [String], prefixes: [String]) -> String? {
        for line in lines {
            for prefix in prefixes {
                if line.lowercased().hasPrefix("\(prefix):") {
                    let value = line.dropFirst(prefix.count + 1).trimmingCharacters(in: .whitespacesAndNewlines)
                    if !value.isEmpty {
                        return value
                    }
                }
            }
        }
        return nil
    }

    private static func fallbackMedicationName(from lines: [String]) -> String? {
        let blockedTokens = [
            "take", "tablet", "capsule", "caps", "route", "frequency", "refill",
            "quantity", "instructions", "prescriber", "pharmacy", "patient", "sig"
        ]

        for line in lines {
            let lower = line.lowercased()
            if blockedTokens.contains(where: { lower.contains($0) }) {
                continue
            }
            if line.rangeOfCharacter(from: .letters) == nil {
                continue
            }
            let cleaned = stripInstructionPrefix(from: line)
            if cleaned.count >= 3 {
                return cleaned
            }
        }
        return nil
    }

    private static func stripInstructionPrefix(from value: String) -> String {
        value
            .replacingOccurrences(of: "Rx", with: "", options: .caseInsensitive)
            .replacingOccurrences(of: "Drug", with: "", options: .caseInsensitive)
            .replacingOccurrences(of: "Medication", with: "", options: .caseInsensitive)
            .replacingOccurrences(of: ":", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func extractDose(from text: String) -> (value: String, unit: DosageUnit, rawToken: String)? {
        let pattern = #"(?i)\b(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|units?|tablets?|capsules?)\b"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return nil }
        let nsRange = NSRange(text.startIndex..<text.endIndex, in: text)
        guard let match = regex.firstMatch(in: text, options: [], range: nsRange),
              let valueRange = Range(match.range(at: 1), in: text),
              let unitRange = Range(match.range(at: 2), in: text),
              let tokenRange = Range(match.range, in: text) else {
            return nil
        }

        let value = String(text[valueRange]).trimmingCharacters(in: .whitespacesAndNewlines)
        let rawUnit = String(text[unitRange]).lowercased()
        let rawToken = String(text[tokenRange])

        let unit: DosageUnit
        switch rawUnit {
        case "mcg":
            unit = .mcg
        case "g":
            unit = .g
        case "ml":
            unit = .ml
        case "unit", "units":
            unit = .units
        case "tablet", "tablets":
            unit = .tablets
        case "capsule", "capsules":
            unit = .capsules
        default:
            unit = .mg
        }

        return (value: value, unit: unit, rawToken: rawToken)
    }

    private static func parseFrequency(from lowerText: String) -> MedicationFrequency? {
        if lowerText.contains("as needed") || lowerText.contains(" prn ") {
            return .asNeeded
        }
        if lowerText.contains("four times daily") || lowerText.contains(" qid") {
            return .fourTimesDaily
        }
        if lowerText.contains("three times daily") || lowerText.contains(" tid") {
            return .threeTimesDaily
        }
        if lowerText.contains("twice daily") || lowerText.contains(" bid") || lowerText.contains("2 times daily") {
            return .twiceDaily
        }
        if lowerText.contains("every other day") {
            return .everyOtherDay
        }
        if lowerText.contains("biweekly") || lowerText.contains("every 2 weeks") {
            return .biweekly
        }
        if lowerText.contains("weekly") {
            return .weekly
        }
        if lowerText.contains("monthly") {
            return .monthly
        }
        if lowerText.contains("once daily") || lowerText.contains("daily") || lowerText.contains("every day") {
            return .daily
        }
        return nil
    }

    private static func parseRoute(from lowerText: String) -> AdministrationRoute? {
        if lowerText.contains("sublingual") {
            return .sublingual
        }
        if lowerText.contains("topical") {
            return .topical
        }
        if lowerText.contains("intravenous") || lowerText.contains(" iv ") {
            return .intravenous
        }
        if lowerText.contains("injection") || lowerText.contains("inject") {
            return .injection
        }
        if lowerText.contains("inhalation") || lowerText.contains("inhale") {
            return .inhalation
        }
        if lowerText.contains("rectal") {
            return .rectal
        }
        if lowerText.contains("ophthalmic") || lowerText.contains("eye") {
            return .ophthalmic
        }
        if lowerText.contains("otic") || lowerText.contains("ear") {
            return .otic
        }
        if lowerText.contains("nasal") {
            return .nasal
        }
        if lowerText.contains("patch") || lowerText.contains("transdermal") {
            return .transdermal
        }
        if lowerText.contains("oral") || lowerText.contains("by mouth") || lowerText.contains(" po ") {
            return .oral
        }
        return nil
    }

    private static func parseReminderTime(from lowerText: String, referenceDate: Date) -> Date? {
        let explicitTimePattern = #"(?i)\b(1[0-2]|0?[1-9]):([0-5][0-9])\s*(am|pm)\b"#
        if let regex = try? NSRegularExpression(pattern: explicitTimePattern),
           let match = regex.firstMatch(in: lowerText, options: [], range: NSRange(lowerText.startIndex..<lowerText.endIndex, in: lowerText)),
           let hourRange = Range(match.range(at: 1), in: lowerText),
           let minuteRange = Range(match.range(at: 2), in: lowerText),
           let periodRange = Range(match.range(at: 3), in: lowerText) {
            let rawHour = Int(lowerText[hourRange]) ?? 8
            let minute = Int(lowerText[minuteRange]) ?? 0
            let period = String(lowerText[periodRange]).lowercased()
            var hour = rawHour % 12
            if period == "pm" {
                hour += 12
            }
            return timestamp(hour: hour, minute: minute, referenceDate: referenceDate)
        }

        if lowerText.contains("bedtime") || lowerText.contains("at night") {
            return timestamp(hour: 21, minute: 0, referenceDate: referenceDate)
        }
        if lowerText.contains("evening") || lowerText.contains("with dinner") {
            return timestamp(hour: 18, minute: 0, referenceDate: referenceDate)
        }
        if lowerText.contains("morning") || lowerText.contains("before breakfast") {
            return timestamp(hour: 8, minute: 0, referenceDate: referenceDate)
        }
        if lowerText.contains("noon") || lowerText.contains("lunch") {
            return timestamp(hour: 12, minute: 0, referenceDate: referenceDate)
        }
        return nil
    }

    private static func timestamp(hour: Int, minute: Int, referenceDate: Date) -> Date? {
        Calendar.current.date(bySettingHour: hour, minute: minute, second: 0, of: referenceDate)
    }
}

#if canImport(UIKit) && canImport(VisionKit) && canImport(Vision)
private struct PharmacyDocumentScannerSheet: UIViewControllerRepresentable {
    let onAutofillParsed: (PharmacyMedicationAutofill) -> Void
    let onFailure: (String) -> Void

    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let controller = VNDocumentCameraViewController()
        controller.delegate = context.coordinator
        return controller
    }

    func updateUIViewController(_ uiViewController: VNDocumentCameraViewController, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        private let parent: PharmacyDocumentScannerSheet

        init(parent: PharmacyDocumentScannerSheet) {
            self.parent = parent
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
            parent.dismiss()
        }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
            parent.onFailure(error.localizedDescription)
            parent.dismiss()
        }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            DispatchQueue.global(qos: .userInitiated).async { [parent] in
                do {
                    let text = try Self.extractRecognizedText(from: scan)
                    let autofill = PharmacyDocumentParser.parse(text: text)
                    DispatchQueue.main.async {
                        if autofill.isMeaningful {
                            parent.onAutofillParsed(autofill)
                        } else {
                            parent.onFailure("No medication details were detected in that document.")
                        }
                        parent.dismiss()
                    }
                } catch {
                    DispatchQueue.main.async {
                        parent.onFailure("Could not read the pharmacy document. Please try a clearer scan.")
                        parent.dismiss()
                    }
                }
            }
        }

        private static func extractRecognizedText(from scan: VNDocumentCameraScan) throws -> String {
            var textLines: [String] = []

            for pageIndex in 0..<scan.pageCount {
                let image = scan.imageOfPage(at: pageIndex)
                guard let cgImage = image.cgImage else { continue }

                let request = VNRecognizeTextRequest()
                request.recognitionLevel = .accurate
                request.usesLanguageCorrection = true
                request.recognitionLanguages = ["en-US"]

                let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
                try handler.perform([request])

                let observations = request.results ?? []
                let pageLines = observations.compactMap { $0.topCandidates(1).first?.string }
                textLines.append(contentsOf: pageLines)
            }

            return textLines.joined(separator: "\n")
        }
    }
}
#endif

private struct ReminderEditorSheet: View {
    let medications: [Medication]
    let onSave: (MedicationReminder) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var selectedMedicationId: UUID?
    @State private var timePreset: ReminderTimingPreset = .custom
    @State private var selectedQuickPreset: ReminderQuickPreset?
    @State private var time = Date()
    @State private var repeatInterval: MedicationReminder.RepeatInterval = .daily
    @State private var soundName = MedicationReminder.availableSounds.first ?? "Default"
    @State private var useVibration = true

    var body: some View {
        NavigationStack {
            Form {
                Section("One-Tap Presets") {
                    Text("Use quick templates to match common routines.")
                        .font(.caption)
                        .foregroundColor(.secondary)

                    ForEach(ReminderQuickPreset.allCases) { preset in
                        Button {
                            applyQuickPreset(preset)
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 4) {
                                    Label(preset.title, systemImage: preset.icon)
                                        .font(.subheadline.weight(.semibold))
                                    Text(preset.subtitle)
                                        .font(.caption)
                                        .foregroundColor(.secondary)
                                }
                                Spacer()
                                if selectedQuickPreset == preset {
                                    Image(systemName: "checkmark.circle.fill")
                                        .foregroundColor(.green)
                                } else {
                                    Image(systemName: "circle")
                                        .foregroundColor(.secondary.opacity(0.4))
                                }
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }

                Section("Medication") {
                    Picker("Medication", selection: $selectedMedicationId) {
                        ForEach(medications) { medication in
                            Text(medication.name).tag(Optional(medication.id))
                        }
                    }
                }

                Section("Reminder") {
                    Picker("Quick Time", selection: $timePreset) {
                        ForEach(ReminderTimingPreset.allCases) { preset in
                            Text(preset.rawValue).tag(preset)
                        }
                    }

                    DatePicker(
                        repeatInterval.isIntervalBased ? "Start Time" : "Time",
                        selection: $time,
                        displayedComponents: .hourAndMinute
                    )
                    Picker("Repeat", selection: $repeatInterval) {
                        ForEach(MedicationReminder.RepeatInterval.allCases, id: \.self) { interval in
                            Text(interval.rawValue).tag(interval)
                        }
                    }
                    Picker("Sound", selection: $soundName) {
                        ForEach(MedicationReminder.availableSounds, id: \.self) { sound in
                            Text(sound).tag(sound)
                        }
                    }
                    Toggle("Vibration", isOn: $useVibration)
                }

                Section("Medication Safety Tips") {
                    Text("Based on Johns Hopkins medication management guidance:")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    Text("Keep an up-to-date medication list and review it regularly with your care team.")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    Text("Use one pharmacy when possible to reduce interaction and duplication risks.")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    Text("Use reminders and organizers to support adherence for complex schedules.")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    if let guidanceURL = URL(string: "https://www.hopkinsmedicine.org/health/wellness-and-prevention/help-for-managing-multiple-medications") {
                        Link("View Johns Hopkins guidance", destination: guidanceURL)
                            .font(.caption.weight(.semibold))
                    }
                }
            }
            .navigationTitle("Add Reminder")
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("Cancel") {
                        dismiss()
                    }
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Save") {
                        guard let medicationId = selectedMedicationId else { return }
                        let reminder = MedicationReminder(
                            id: UUID(),
                            medicationId: medicationId,
                            time: time,
                            isEnabled: true,
                            soundName: soundName,
                            useVibration: useVibration,
                            repeatInterval: repeatInterval,
                            notificationId: nil
                        )
                        onSave(reminder)
                        dismiss()
                    }
                    .disabled(selectedMedicationId == nil)
                }
            }
            .onAppear {
                if selectedMedicationId == nil {
                    selectedMedicationId = medications.first?.id
                }
                if timePreset == .custom {
                    timePreset = inferredTimingPreset(from: time)
                }
            }
            .onChange(of: timePreset) { _, preset in
                applyTimePreset(preset)
                if selectedQuickPreset?.timingPreset != preset {
                    selectedQuickPreset = nil
                }
            }
        }
    }

    private func applyQuickPreset(_ preset: ReminderQuickPreset) {
        selectedQuickPreset = preset
        repeatInterval = preset.repeatInterval
        if let timingPreset = preset.timingPreset {
            timePreset = timingPreset
            applyTimePreset(timingPreset)
        } else {
            timePreset = .custom
            if let explicitTime = preset.explicitTime {
                time = Calendar.current.date(
                    bySettingHour: explicitTime.hour,
                    minute: explicitTime.minute,
                    second: 0,
                    of: Date()
                ) ?? time
            }
        }
    }

    private func applyTimePreset(_ preset: ReminderTimingPreset) {
        guard let components = preset.timeComponents else { return }
        time = Calendar.current.date(
            bySettingHour: components.hour ?? 8,
            minute: components.minute ?? 0,
            second: 0,
            of: Date()
        ) ?? time
    }

    private func inferredTimingPreset(from date: Date) -> ReminderTimingPreset {
        let hour = Calendar.current.component(.hour, from: date)
        switch hour {
        case 5..<11:
            return .morning
        case 11..<15:
            return .noon
        case 15..<21:
            return .evening
        case 21...23, 0..<5:
            return .bedtime
        default:
            return .custom
        }
    }

    private enum ReminderQuickPreset: String, CaseIterable, Identifiable {
        case morningDaily
        case bedtimeDaily
        case eveningDaily
        case every8Hours
        case every12Hours

        var id: String { rawValue }

        var title: String {
            switch self {
            case .morningDaily:
                return "Daily Morning"
            case .bedtimeDaily:
                return "Before Bed"
            case .eveningDaily:
                return "Daily Evening"
            case .every8Hours:
                return "Every 8 Hours"
            case .every12Hours:
                return "Every 12 Hours"
            }
        }

        var subtitle: String {
            switch self {
            case .morningDaily:
                return "Once daily at 8:00 AM."
            case .bedtimeDaily:
                return "Once daily at 9:00 PM."
            case .eveningDaily:
                return "Once daily at 6:00 PM."
            case .every8Hours:
                return "Three evenly spaced reminders per day."
            case .every12Hours:
                return "Two evenly spaced reminders per day."
            }
        }

        var icon: String {
            switch self {
            case .morningDaily:
                return "sunrise.fill"
            case .bedtimeDaily:
                return "moon.stars.fill"
            case .eveningDaily:
                return "sun.max.fill"
            case .every8Hours:
                return "8.circle.fill"
            case .every12Hours:
                return "12.circle.fill"
            }
        }

        var repeatInterval: MedicationReminder.RepeatInterval {
            switch self {
            case .every8Hours:
                return .every8Hours
            case .every12Hours:
                return .every12Hours
            default:
                return .daily
            }
        }

        var timingPreset: ReminderTimingPreset? {
            switch self {
            case .morningDaily, .every8Hours, .every12Hours:
                return .morning
            case .eveningDaily:
                return .evening
            case .bedtimeDaily:
                return .bedtime
            }
        }

        var explicitTime: (hour: Int, minute: Int)? {
            nil
        }
    }
}

private struct DiagnosisCodeEditorSheet: View {
    let onSave: (DiagnosisCodeEntry) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var code = ""
    @State private var title = ""
    @State private var codingSystem: DiagnosisCodingSystem = .icd10

    var body: some View {
        NavigationStack {
            Form {
                Section("Diagnosis") {
                    TextField("Code (e.g., I10)", text: $code)
                        .textInputAutocapitalization(.characters)
                    TextField("Description", text: $title)

                    Picker("Coding System", selection: $codingSystem) {
                        ForEach(DiagnosisCodingSystem.allCases) { system in
                            Text(system.rawValue).tag(system)
                        }
                    }
                }
            }
            .navigationTitle("Add Diagnosis")
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Save") {
                        let diagnosis = DiagnosisCodeEntry(
                            code: code.trimmingCharacters(in: .whitespacesAndNewlines).uppercased(),
                            title: title.trimmingCharacters(in: .whitespacesAndNewlines),
                            codingSystem: codingSystem,
                            source: .manual
                        )
                        onSave(diagnosis)
                        dismiss()
                    }
                    .disabled(code.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                              title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
    }
}

private struct MedicationLogbookView: View {
    @EnvironmentObject private var medicationStore: MedicationStore

    var body: some View {
        List {
            if medicationStore.recentLogEntries.isEmpty {
                Text("No medication logs have been recorded yet.")
                    .foregroundColor(.secondary)
            } else {
                ForEach(medicationStore.recentLogEntries) { entry in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(entry.medicationName)
                                .font(.subheadline.weight(.semibold))
                            Spacer()
                            Label(entry.status.rawValue, systemImage: entry.status.icon)
                                .font(.caption)
                                .foregroundColor(entry.status.color)
                        }

                        Text("Scheduled: \(entry.scheduledTime.formatted(date: .abbreviated, time: .shortened))")
                            .font(.caption2)
                            .foregroundColor(.secondary)

                        if let actualTime = entry.actualTime {
                            Text("Logged: \(actualTime.formatted(date: .abbreviated, time: .shortened))")
                                .font(.caption2)
                                .foregroundColor(.secondary)
                        }

                        if let notes = entry.notes, !notes.isEmpty {
                            Text(notes)
                                .font(.caption2)
                                .foregroundColor(.secondary)
                        }
                    }
                    .swipeActions(edge: .trailing) {
                        Button(role: .destructive) {
                            medicationStore.clearLogEntry(id: entry.id)
                        } label: {
                            Label("Delete", systemImage: "trash")
                        }
                    }
                }
            }
        }
        .navigationTitle("Medication Logbook")
    }
}
