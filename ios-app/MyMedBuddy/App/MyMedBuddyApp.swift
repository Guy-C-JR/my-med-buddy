/*
 MyMedBuddy - iOS Application
 Main application entry point with SwiftUI lifecycle.

 This app provides:
 - Medication management and tracking
 - Drug-drug interaction checking
 - Voice-activated AI assistant
 - Medication photo recognition
 - Health data integration
*/

import SwiftUI
import HealthKit
import UserNotifications
import UIKit
import AppIntents

@main
struct MyMedBuddyApp: App {
    // State objects for dependency injection
    @StateObject private var authManager = AuthenticationManager()
    @StateObject private var medicationStore = MedicationStore()
    @StateObject private var voiceAssistant = VoiceAssistantManager()
    @StateObject private var healthKitManager = HealthKitManager()
    @StateObject private var notificationManager = NotificationManager()
    @AppStorage("appearanceMode") private var appearanceMode: AppearanceMode = .system

    // Scene phase for handling app lifecycle
    @Environment(\.scenePhase) private var scenePhase

    init() {
        // Configure appearance
        configureAppearance()

        // Register for push notifications
        registerForNotifications()
    }

    var body: some Scene {
        WindowGroup {
            RootThemeContainer(appearanceMode: appearanceMode) {
                ContentView()
                    .environmentObject(authManager)
                    .environmentObject(medicationStore)
                    .environmentObject(voiceAssistant)
                    .environmentObject(healthKitManager)
                    .environmentObject(notificationManager)
                    .onAppear {
                        setupVoiceActivation()
                    }
                }
        }
        .onChange(of: scenePhase) { oldPhase, newPhase in
            handleScenePhaseChange(from: oldPhase, to: newPhase)
        }
    }

    // MARK: - Configuration

    private func configureAppearance() {
        // Configure navigation bar
        let navBarAppearance = UINavigationBarAppearance()
        navBarAppearance.configureWithDefaultBackground()
        navBarAppearance.titleTextAttributes = [.foregroundColor: UIColor.label]
        navBarAppearance.largeTitleTextAttributes = [.foregroundColor: UIColor.label]

        UINavigationBar.appearance().standardAppearance = navBarAppearance
        UINavigationBar.appearance().compactAppearance = navBarAppearance
        UINavigationBar.appearance().scrollEdgeAppearance = navBarAppearance

        // Configure tab bar
        let tabBarAppearance = UITabBarAppearance()
        tabBarAppearance.configureWithDefaultBackground()
        UITabBar.appearance().standardAppearance = tabBarAppearance
        UITabBar.appearance().scrollEdgeAppearance = tabBarAppearance
    }

    private func registerForNotifications() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { granted, error in
            if granted {
                DispatchQueue.main.async {
                    UIApplication.shared.registerForRemoteNotifications()
                }
            }
        }
    }

    private func setupVoiceActivation() {
        // Initialize voice activation with wake words
        voiceAssistant.applyDeveloperVoiceOverrideIfNeeded()
        voiceAssistant.registerWakeWords(["Hey Med Buddy", "Hey Buddy"])
#if !targetEnvironment(simulator)
        voiceAssistant.startListening()
#endif
    }

    private func handleScenePhaseChange(from oldPhase: ScenePhase, to newPhase: ScenePhase) {
        switch newPhase {
        case .active:
            // Resume voice listening when app becomes active
            voiceAssistant.applyDeveloperVoiceOverrideIfNeeded()
#if !targetEnvironment(simulator)
            voiceAssistant.startListening()
#endif
            medicationStore.checkMissedMedications()

        case .inactive:
            // Pause non-essential operations
            break

        case .background:
            // Save state and pause voice listening
            voiceAssistant.pauseListening()
            medicationStore.saveState()

        @unknown default:
            break
        }
    }
}

private struct RootThemeContainer<Content: View>: View {
    let appearanceMode: AppearanceMode
    let content: Content

    @Environment(\.colorScheme) private var systemColorScheme

    init(
        appearanceMode: AppearanceMode,
        @ViewBuilder content: () -> Content
    ) {
        self.appearanceMode = appearanceMode
        self.content = content()
    }

    var body: some View {
        content
            .environment(\.appTheme, AppTheme.resolve(mode: appearanceMode, systemScheme: systemColorScheme))
            .preferredColorScheme(appearanceMode.colorSchemeOverride)
    }
}

// MARK: - Content View

struct ContentView: View {
    @EnvironmentObject var authManager: AuthenticationManager
    @EnvironmentObject var medicationStore: MedicationStore

    var body: some View {
        Group {
            if authManager.isAuthenticated {
                MainTabView()
            } else {
                AuthenticationView()
            }
        }
        .animation(.easeInOut, value: authManager.isAuthenticated)
    }
}

// MARK: - Main Tab View

struct MainTabView: View {
    @State private var selectedTab = 0
    @EnvironmentObject var voiceAssistant: VoiceAssistantManager

    var body: some View {
        TabView(selection: $selectedTab) {
            HomeView()
                .tabItem {
                    Label("Home", systemImage: "house.fill")
                }
                .tag(0)

            MedicationAssistantView()
                .tabItem {
                    Label("AI", systemImage: "brain.head.profile")
                }
                .tag(1)

            MedicationsView()
                .tabItem {
                    Label("Medications", systemImage: "pills.fill")
                }
                .tag(2)

            MedicationScannerView()
                .tabItem {
                    Label("Scan", systemImage: "camera.viewfinder")
                }
                .tag(3)

            RemindersView()
                .tabItem {
                    Label("Reminders", systemImage: "bell.fill")
                }
                .tag(4)

            ProfileView()
                .tabItem {
                    Label("Profile", systemImage: "person.fill")
                }
                .tag(5)
        }
        .overlay(alignment: .bottom) {
            if voiceAssistant.isProcessing || voiceAssistant.isWakeWordActive || !voiceAssistant.transcribedText.isEmpty {
                VoiceAssistantOverlay()
                    .padding(.horizontal, 12)
                    .padding(.bottom, 88)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .animation(.easeInOut(duration: 0.2), value: voiceAssistant.isProcessing)
        .animation(.easeInOut(duration: 0.2), value: voiceAssistant.isWakeWordActive)
        .animation(.easeInOut(duration: 0.2), value: voiceAssistant.transcribedText)
    }
}

// MARK: - Voice Assistant Overlay

struct VoiceAssistantOverlay: View {
    @EnvironmentObject var voiceAssistant: VoiceAssistantManager
    @State private var isExpanded = false

    private var hasDetail: Bool {
        !(voiceAssistant.transcribedText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) ||
        ((voiceAssistant.lastResponse?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) == false) ||
        voiceAssistant.lastResponseBlockedByEvidenceGuard
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Image(systemName: voiceAssistant.isProcessing ? "waveform.circle.fill" : "mic.circle.fill")
                    .font(.title3)
                    .foregroundStyle(.blue)

                Text(voiceAssistant.statusMessage)
                    .font(.subheadline)
                    .lineLimit(1)
                    .foregroundColor(.primary)

                Spacer(minLength: 8)

                if voiceAssistant.isProcessing {
                    ProgressView()
                        .scaleEffect(0.85)
                }

                if hasDetail {
                    Button {
                        withAnimation(.easeInOut(duration: 0.2)) {
                            isExpanded.toggle()
                        }
                    } label: {
                        Image(systemName: isExpanded ? "chevron.down.circle.fill" : "chevron.up.circle.fill")
                            .font(.body)
                            .foregroundColor(.secondary)
                    }
                    .buttonStyle(.plain)
                }

                Button {
                    voiceAssistant.pauseListening()
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.body)
                        .foregroundColor(.secondary)
                }
                .buttonStyle(.plain)
            }

            if isExpanded {
                if !voiceAssistant.transcribedText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    Text("Heard: \(voiceAssistant.transcribedText)")
                        .font(.caption)
                        .foregroundColor(.secondary)
                        .lineLimit(2)
                }

                if let response = voiceAssistant.lastResponse, !response.isEmpty {
                    Text(response)
                        .font(.caption)
                        .lineLimit(4)
                        .foregroundColor(.primary)
                }

                if voiceAssistant.lastResponseBlockedByEvidenceGuard {
                    Button("Provide a report or guideline excerpt") {
                        voiceAssistant.provideEvidencePromptHint()
                    }
                    .font(.caption.weight(.semibold))
                }
            }
        }
        .onChange(of: voiceAssistant.isProcessing) { _, processing in
            if processing {
                isExpanded = false
            }
        }
        .padding(12)
        .frame(maxWidth: 360, alignment: .leading)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .shadow(color: .black.opacity(0.15), radius: 10, x: 0, y: 3)
    }
}

// MARK: - Preview

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        ContentView()
            .environmentObject(AuthenticationManager())
            .environmentObject(MedicationStore())
            .environmentObject(VoiceAssistantManager())
            .environmentObject(HealthKitManager())
            .environmentObject(NotificationManager())
    }
}
