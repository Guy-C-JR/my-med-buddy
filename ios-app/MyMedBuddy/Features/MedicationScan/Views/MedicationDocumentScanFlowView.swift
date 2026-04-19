import SwiftUI
import PhotosUI
import UniformTypeIdentifiers

struct MedicationDocumentScanFlowView: View {
    @Environment(\.appTheme) private var theme
    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var medicationStore: MedicationStore
    @EnvironmentObject private var notificationManager: NotificationManager
    @StateObject private var viewModel = MedicationDocumentScanViewModel()
    @State private var showingScanner = false
    @State private var showingFileImporter = false
    @State private var selectedPhotoItems: [PhotosPickerItem] = []

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: theme.spacing.lg) {
                    switch viewModel.phase {
                    case .entry:
                        entryContent
                    case .processing:
                        processingContent
                    case .review:
                        reviewContent
                    case .reminderPrompt:
                        reminderPromptContent
                    case .reminderSchedule:
                        reminderScheduleContent
                    case .safetyPrompt:
                        safetyPromptContent
                    case .results:
                        resultsContent
                    }
                }
                .padding(theme.spacing.lg)
            }
            .background(theme.colors.bgPrimary.ignoresSafeArea())
            .navigationTitle("Pharmacy Document Intake")
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("Close") {
                        dismiss()
                    }
                }
            }
        }
        .sheet(isPresented: $showingScanner) {
            scannerSheet
        }
        .fileImporter(
            isPresented: $showingFileImporter,
            allowedContentTypes: [.image],
            allowsMultipleSelection: true
        ) { result in
            switch result {
            case .success(let urls):
                viewModel.importFiles(urls, currentMedications: medicationStore.medications)
            case .failure(let error):
                viewModel.errorMessage = error.localizedDescription
                viewModel.showError = true
            }
        }
        .onChange(of: selectedPhotoItems) { _, items in
            guard !items.isEmpty else { return }
            viewModel.importPhotos(items, currentMedications: medicationStore.medications)
            selectedPhotoItems = []
        }
        .alert("Scan Error", isPresented: $viewModel.showError) {
            Button("OK", role: .cancel) { }
        } message: {
            Text(viewModel.errorMessage)
        }
    }

    private var entryContent: some View {
        VStack(spacing: theme.spacing.lg) {
            PanelCard {
                VStack(alignment: .leading, spacing: theme.spacing.md) {
                    Text("Scan Pharmacy Document")
                        .font(theme.typography.title)
                        .foregroundStyle(theme.colors.textPrimary)
                    Text("Take a photo of a prescription sheet, medication insert, or pharmacy printout and I’ll turn it into simple review cards.")
                        .font(theme.typography.body)
                        .foregroundStyle(theme.colors.textSecondary)
                    PrimaryButton(title: "Scan Pharmacy Document", icon: "doc.text.viewfinder") {
                        showingScanner = true
                    }
                    PhotosPicker(
                        selection: $selectedPhotoItems,
                        maxSelectionCount: 6,
                        matching: .images
                    ) {
                        photoImportButton
                    }
                    .buttonStyle(.plain)
                    Button {
                        showingFileImporter = true
                    } label: {
                        fileImportButton
                    }
                    .buttonStyle(.plain)
                }
            }

            PanelCard(altStyle: true) {
                VStack(alignment: .leading, spacing: theme.spacing.sm) {
                    Text("What happens next")
                        .font(theme.typography.headline)
                        .foregroundStyle(theme.colors.textPrimary)
                    Text("I’ll read the document, look for QR codes, extract medication details, and ask only short confirmation questions before anything is added.")
                        .font(theme.typography.supporting)
                        .foregroundStyle(theme.colors.textSecondary)
                    Text("You can also choose existing photos from your library, including HEIC images.")
                        .font(theme.typography.supporting)
                        .foregroundStyle(theme.colors.textSecondary)
                    Text("If a scan image is in Downloads or Files, choose Import from Files and I’ll process it the same way.")
                        .font(theme.typography.supporting)
                        .foregroundStyle(theme.colors.textSecondary)
                }
            }
        }
    }

    private var processingContent: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.md) {
                Text("Processing scan")
                    .font(theme.typography.title)
                    .foregroundStyle(theme.colors.textPrimary)
                Text("This usually takes a moment.")
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textSecondary)

                ForEach(MedicationDocumentProcessingStep.allCases) { step in
                    HStack(spacing: theme.spacing.sm) {
                        Image(systemName: iconName(for: step))
                            .foregroundStyle(color(for: step))
                        Text(step.rawValue)
                            .font(theme.typography.body)
                            .foregroundStyle(theme.colors.textPrimary)
                    }
                }
            }
        }
    }

    private var reviewContent: some View {
        VStack(spacing: theme.spacing.lg) {
            if let candidate = viewModel.currentCandidate {
                PanelCard {
                    VStack(alignment: .leading, spacing: theme.spacing.md) {
                        Text("Medication Review")
                            .font(theme.typography.title)
                            .foregroundStyle(theme.colors.textPrimary)

                        if let response = viewModel.response {
                            Text("Medication \(viewModel.currentCandidateIndex + 1) of \(response.candidateMedications.count)")
                                .font(theme.typography.supporting)
                                .foregroundStyle(theme.colors.textSecondary)
                        }

                        VStack(alignment: .leading, spacing: theme.spacing.sm) {
                            Text(candidate.primaryDisplayName)
                                .font(theme.typography.headline)
                                .foregroundStyle(theme.colors.textPrimary)
                            if !candidate.strengthSummary.isEmpty {
                                Text(candidate.strengthSummary)
                                    .font(theme.typography.body)
                                    .foregroundStyle(theme.colors.textSecondary)
                            }
                            if let route = candidate.routeOfAdministration {
                                Text("Route: \(route)")
                                    .font(theme.typography.body)
                                    .foregroundStyle(theme.colors.textSecondary)
                            }
                            if let frequency = candidate.frequency {
                                Text("Frequency: \(displayFrequency(frequency))")
                                    .font(theme.typography.body)
                                    .foregroundStyle(theme.colors.textSecondary)
                            }
                            Text("Source confidence: \(candidate.confidenceLabel)")
                                .font(theme.typography.supporting)
                                .foregroundStyle(candidate.scanConfidence >= 0.85 ? SafetyLevel.ok.color : SafetyLevel.caution.color)
                        }

                        barcodeMatchCard(for: candidate)

                        if let duplicateSummary = viewModel.currentDuplicateSummary {
                            statusCard(
                                title: "Possible Duplicate",
                                message: duplicateSummary,
                                level: .caution
                            )
                        }

                        if !candidate.extractionWarnings.isEmpty {
                            statusCard(
                                title: "Review Needed",
                                message: candidate.extractionWarnings.joined(separator: " "),
                                level: .caution
                            )
                        }

                        HStack(spacing: theme.spacing.md) {
                            SecondaryButton(title: "No", icon: "xmark") {
                                viewModel.declineCurrentCandidate()
                            }
                            PrimaryButton(
                                title: viewModel.currentDuplicateSummary == nil ? "Yes, Add It" : "Yes, Update It",
                                icon: "checkmark"
                            ) {
                                viewModel.acceptCurrentCandidate()
                            }
                        }
                    }
                }
            }
        }
    }

    private var reminderPromptContent: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.md) {
                Text("Reminder")
                    .font(theme.typography.title)
                    .foregroundStyle(theme.colors.textPrimary)
                Text("Would you like a reminder for this medication?")
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textSecondary)
                HStack(spacing: theme.spacing.md) {
                    SecondaryButton(title: "No", icon: "xmark") {
                        viewModel.chooseReminder(false)
                    }
                    PrimaryButton(title: "Yes", icon: "bell") {
                        viewModel.chooseReminder(true)
                    }
                }
            }
        }
    }

    private var reminderScheduleContent: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.md) {
                Text("Reminder Time")
                    .font(theme.typography.title)
                    .foregroundStyle(theme.colors.textPrimary)
                Text("Confirm the time for this reminder.")
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textSecondary)

                DatePicker(
                    "Time",
                    selection: $viewModel.suggestedReminderTime,
                    displayedComponents: .hourAndMinute
                )
                .datePickerStyle(.wheel)

                Picker("Repeat", selection: $viewModel.suggestedRepeatInterval) {
                    Text("Daily").tag("Daily")
                    Text("Weekly").tag("Weekly")
                }
                .pickerStyle(.segmented)

                PrimaryButton(title: "Continue", icon: "arrow.right") {
                    viewModel.continueAfterReminderSelection()
                }
            }
        }
    }

    private var safetyPromptContent: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.md) {
                Text("Safety Review")
                    .font(theme.typography.title)
                    .foregroundStyle(theme.colors.textPrimary)
                Text("Would you like me to compare this against your current medications for possible concerns or interactions?")
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textSecondary)
                HStack(spacing: theme.spacing.md) {
                    SecondaryButton(title: "No", icon: "xmark") {
                        viewModel.chooseSafetyReview(false, medicationStore: medicationStore, notificationManager: notificationManager)
                    }
                    PrimaryButton(title: "Yes", icon: "checkmark.shield") {
                        viewModel.chooseSafetyReview(true, medicationStore: medicationStore, notificationManager: notificationManager)
                    }
                }
            }
        }
    }

    private var resultsContent: some View {
        VStack(spacing: theme.spacing.lg) {
            PanelCard {
                VStack(alignment: .leading, spacing: theme.spacing.md) {
                    Text("Scan Complete")
                        .font(theme.typography.title)
                        .foregroundStyle(theme.colors.textPrimary)
                    Text("I finished reviewing this document.")
                        .font(theme.typography.body)
                        .foregroundStyle(theme.colors.textSecondary)
                }
            }

            if viewModel.addedMedications.isEmpty {
                statusCard(
                    title: "Nothing Added",
                    message: "No medications were added from this scan.",
                    level: .caution
                )
            } else {
                PanelCard {
                    VStack(alignment: .leading, spacing: theme.spacing.sm) {
                        Text("Added to Chart")
                            .font(theme.typography.headline)
                            .foregroundStyle(theme.colors.textPrimary)
                        ForEach(viewModel.addedMedications) { medication in
                            Text("• \(medication.name)")
                                .font(theme.typography.body)
                                .foregroundStyle(theme.colors.textPrimary)
                        }
                    }
                }
            }

            if !viewModel.reminderMessages.isEmpty {
                PanelCard(altStyle: true) {
                    VStack(alignment: .leading, spacing: theme.spacing.sm) {
                        Text("Reminders")
                            .font(theme.typography.headline)
                            .foregroundStyle(theme.colors.textPrimary)
                        ForEach(viewModel.reminderMessages, id: \.self) { message in
                            Text(message)
                                .font(theme.typography.body)
                                .foregroundStyle(theme.colors.textSecondary)
                        }
                    }
                }
            }

            if !viewModel.interactionSummaries.isEmpty {
                VStack(spacing: theme.spacing.md) {
                    ForEach(Array(viewModel.interactionSummaries.enumerated()), id: \.offset) { _, summary in
                        statusCard(
                            title: "Safety Review",
                            message: summary.summary,
                            level: summary.interactions.isEmpty ? .caution : .major
                        )
                    }
                }
            }

            PrimaryButton(title: "Done", icon: "checkmark") {
                dismiss()
            }
            SecondaryButton(title: "Scan Another", icon: "arrow.clockwise") {
                viewModel.restart()
            }
        }
    }

    @ViewBuilder
    private var scannerSheet: some View {
        #if canImport(VisionKit)
        DocumentScannerView(
            onCancel: { showingScanner = false },
            onFailure: { message in
                showingScanner = false
                viewModel.errorMessage = message
                viewModel.showError = true
            },
            onComplete: { images in
                showingScanner = false
                viewModel.beginScan(with: images, currentMedications: medicationStore.medications)
            }
        )
        .ignoresSafeArea()
        #else
        Text("Document scanning is not supported on this device.")
            .padding()
        #endif
    }

    private func iconName(for step: MedicationDocumentProcessingStep) -> String {
        if completed(step) {
            return "checkmark.circle.fill"
        }
        if step == viewModel.progressStep {
            return "clock.badge.checkmark.fill"
        }
        return "circle"
    }

    private func color(for step: MedicationDocumentProcessingStep) -> Color {
        if completed(step) {
            return SafetyLevel.ok.color
        }
        if step == viewModel.progressStep {
            return theme.colors.accentPrimary
        }
        return theme.colors.textSecondary
    }

    private func completed(_ step: MedicationDocumentProcessingStep) -> Bool {
        viewModel.completedSteps.contains(step)
    }

    private func statusCard(title: String, message: String, level: SafetyLevel) -> some View {
        PanelCard(altStyle: true) {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                HStack {
                    Text(title)
                        .font(theme.typography.headline)
                        .foregroundStyle(theme.colors.textPrimary)
                    Spacer()
                    StatusBadge(level: level)
                }
                Text(message)
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textSecondary)
            }
        }
    }

    private var photoImportButton: some View {
        HStack(spacing: theme.spacing.sm) {
            Image(systemName: "photo.on.rectangle.angled")
                .font(.system(size: 17, weight: .semibold))
            Text("Choose Photos")
                .font(theme.typography.body.weight(.semibold))
        }
        .foregroundStyle(theme.colors.accentPrimary)
        .frame(maxWidth: .infinity)
        .padding(.vertical, theme.spacing.md)
        .background(theme.colors.panelAlt)
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(theme.colors.strokeHairline, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }

    private var fileImportButton: some View {
        HStack(spacing: theme.spacing.sm) {
            Image(systemName: "folder")
                .font(.system(size: 17, weight: .semibold))
            Text("Import from Files")
                .font(theme.typography.body.weight(.semibold))
        }
        .foregroundStyle(theme.colors.accentPrimary)
        .frame(maxWidth: .infinity)
        .padding(.vertical, theme.spacing.md)
        .background(theme.colors.panelAlt)
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(theme.colors.strokeHairline, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }

    @ViewBuilder
    private func barcodeMatchCard(for candidate: MedicationExtractionCandidateContract) -> some View {
        let matchedNDC = candidate.provenance?["matched_ndc"] ?? candidate.ndc
        let matchedFromBarcode = candidate.normalizationHook == "rxnorm_ndc_status" && matchedNDC != nil
        if matchedFromBarcode, let matchedNDC {
            PanelCard(altStyle: true) {
                VStack(alignment: .leading, spacing: theme.spacing.sm) {
                    HStack {
                        Text("Matched from barcode")
                            .font(theme.typography.headline)
                            .foregroundStyle(theme.colors.textPrimary)
                        Spacer()
                        StatusBadge(level: .ok)
                    }
                    Text("NDC \(matchedNDC)")
                        .font(theme.typography.body)
                        .foregroundStyle(theme.colors.textPrimary)
                    Text("Confidence: \(candidate.confidenceLabel)")
                        .font(theme.typography.supporting)
                        .foregroundStyle(theme.colors.textSecondary)
                }
            }
        }
    }

    private func displayFrequency(_ raw: String) -> String {
        raw
            .replacingOccurrences(of: "_", with: " ")
            .split(separator: " ")
            .map { $0.capitalized }
            .joined(separator: " ")
    }
}
