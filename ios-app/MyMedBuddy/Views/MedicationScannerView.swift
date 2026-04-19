/*
 Medication Scanner View
 Unified scanning interface for medication bottles, QR codes, barcodes, and individual pill identification.
 Integrates all scanning modes into a single cohesive experience.
*/

import SwiftUI
import AVFoundation
import PhotosUI
import VisionKit
import CryptoKit

// MARK: - Scan Mode Enum

enum ScanMode: String, CaseIterable, Identifiable, Codable {
    case bottle = "Bottle/Label"
    case barcode = "Barcode/QR"
    case pill = "Single Pill"

    var id: String { rawValue }

    var icon: String {
        switch self {
        case .bottle: return "pill.fill"
        case .barcode: return "barcode.viewfinder"
        case .pill: return "circle.fill"
        }
    }

    var description: String {
        switch self {
        case .bottle: return "Scan medication bottle or prescription label"
        case .barcode: return "Scan barcode or QR code on packaging"
        case .pill: return "Identify a single pill by appearance"
        }
    }
}

// MARK: - Main Scanner View

struct MedicationScannerView: View {
    @Environment(\.appTheme) private var theme
    @StateObject private var viewModel = MedicationScannerViewModel()
    @EnvironmentObject var medicationStore: MedicationStore
    @EnvironmentObject var voiceAssistant: VoiceAssistantManager

    @State private var selectedMode: ScanMode = .bottle
    @State private var showingScanner = false
    @State private var showingPhotoLibrary = false
    @State private var showingResults = false
    @State private var showingAddMedication = false
    @State private var showingAddConfirmation = false
    @State private var showingDocumentIntake = false
    @State private var pendingMedicationForProfile: Medication?
    @State private var showingAddStatus = false
    @State private var addStatusMessage = ""

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: theme.spacing.xl) {
                    PanelCard {
                        VStack(alignment: .leading, spacing: theme.spacing.md) {
                            Text("Pharmacy Document Intake")
                                .font(theme.typography.headline)
                                .foregroundStyle(theme.colors.textPrimary)
                            Text("Scan a full pharmacy printout or medication sheet and review simple yes or no confirmations.")
                                .font(theme.typography.supporting)
                                .foregroundStyle(theme.colors.textSecondary)
                            PrimaryButton(title: "Scan Pharmacy Document", icon: "doc.text.viewfinder") {
                                showingDocumentIntake = true
                            }
                        }
                    }

                    scanModeSelector

                    PanelCard {
                        scannerContent
                    }

                    if !viewModel.recentScans.isEmpty {
                        recentScansSection
                    }
                }
                .padding(theme.spacing.lg)
            }
            .background(theme.colors.bgPrimary.ignoresSafeArea())
            .navigationTitle("Scan Medication")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Menu {
                        Button {
                            viewModel.clearRecentScans()
                        } label: {
                            Label("Clear History", systemImage: "trash")
                        }

                        Button {
                            // Show scan history
                        } label: {
                            Label("Scan History", systemImage: "clock.arrow.circlepath")
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                }
            }
            .sheet(isPresented: $showingScanner) {
                scannerSheet
            }
            .sheet(isPresented: $showingResults) {
                if let result = viewModel.scanResult {
                    ScanResultsView(result: result, onAddMedication: {
                        showingResults = false
                        showingAddMedication = true
                    })
                }
            }
            .sheet(isPresented: $showingAddMedication) {
                if let medication = viewModel.scannedMedication {
                    AddMedicationView(preFilled: medication)
                }
            }
            .sheet(isPresented: $showingDocumentIntake) {
                MedicationDocumentScanFlowView()
                    .environmentObject(medicationStore)
                    .environmentObject(voiceAssistant)
            }
            .photosPicker(isPresented: $showingPhotoLibrary,
                         selection: $viewModel.selectedPhotoItem,
                         matching: .images)
            .onChange(of: viewModel.scanResult?.id) { _, resultID in
                guard resultID != nil, let result = viewModel.scanResult else { return }
                if result.identified, let scannedMedication = viewModel.scannedMedication {
                    pendingMedicationForProfile = scannedMedication
                    showingAddConfirmation = true
                } else {
                    showingResults = true
                }
            }
            .alert("Add to Active Medications?", isPresented: $showingAddConfirmation, presenting: pendingMedicationForProfile) { medication in
                Button("Add as Active") {
                    addScannedMedicationToProfile(medication)
                    viewModel.recordScanDecision(
                        action: "accepted_active",
                        medicationName: medication.name
                    )
                }
                Button("Review Details") {
                    viewModel.recordScanDecision(
                        action: "review_details",
                        medicationName: medication.name
                    )
                    showingResults = true
                }
                Button("Not Now", role: .cancel) {
                    viewModel.recordScanDecision(
                        action: "dismissed",
                        medicationName: medication.name
                    )
                    showingResults = true
                }
            } message: { medication in
                Text("We identified \(medication.name). Add it to your profile as a medication you are actively taking?")
            }
            .alert("Medication Profile Updated", isPresented: $showingAddStatus) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(addStatusMessage)
            }
            .alert("Scan Error", isPresented: $viewModel.showError) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(viewModel.errorMessage)
            }
        }
    }

    // MARK: - Mode Selector

    private var scanModeSelector: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.md) {
                Text("Scan & Verify")
                    .font(theme.typography.headline)
                    .foregroundStyle(theme.colors.textPrimary)

                HStack(spacing: theme.spacing.sm) {
                    ForEach(ScanMode.allCases) { mode in
                        ScanModeButton(
                            mode: mode,
                            isSelected: selectedMode == mode
                        ) {
                            withAnimation(.spring(response: 0.3)) {
                                selectedMode = mode
                            }
                        }
                    }
                }

                Text(selectedMode.description)
                    .font(theme.typography.supporting)
                    .foregroundStyle(theme.colors.textSecondary)
                    .animation(.easeInOut, value: selectedMode)
            }
        }
    }

    // MARK: - Scanner Content

    @ViewBuilder
    private var scannerContent: some View {
        switch selectedMode {
        case .bottle:
            BottleScanContent(
                capturedImage: viewModel.capturedImage,
                isProcessing: viewModel.isProcessing,
                onTakePhoto: { showingScanner = true },
                onChoosePhoto: { showingPhotoLibrary = true },
                onClear: { viewModel.clearCapture() }
            )

        case .barcode:
            BarcodeScanContent(
                lastScannedCode: viewModel.lastScannedCode,
                isProcessing: viewModel.isProcessing,
                onStartScan: { showingScanner = true },
                onClear: { viewModel.clearCapture() }
            )

        case .pill:
            PillScanContent(
                capturedImage: viewModel.capturedImage,
                isProcessing: viewModel.isProcessing,
                onTakePhoto: { showingScanner = true },
                onChoosePhoto: { showingPhotoLibrary = true },
                onClear: { viewModel.clearCapture() },
                onManualSearch: { viewModel.showManualPillSearch = true }
            )
        }
    }

    // MARK: - Scanner Sheet

    @ViewBuilder
    private var scannerSheet: some View {
        switch selectedMode {
        case .bottle, .pill:
            CameraCapture(
                capturedImage: $viewModel.capturedImage,
                scanMode: selectedMode
            )
            .ignoresSafeArea()
            .onChange(of: viewModel.capturedImage) { _, image in
                if image != nil {
                    showingScanner = false
                    viewModel.processCapture(mode: selectedMode)
                }
            }

        case .barcode:
            BarcodeScannerView(
                scannedCode: $viewModel.lastScannedCode,
                onCodeScanned: { code in
                    showingScanner = false
                    viewModel.processBarcode(code)
                }
            )
            .ignoresSafeArea()
        }
    }

    // MARK: - Recent Scans Section

    private var recentScansSection: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.md) {
                Text("Recent Scans")
                    .font(theme.typography.headline)
                    .foregroundStyle(theme.colors.textPrimary)

                ForEach(viewModel.recentScans.prefix(5)) { scan in
                    RecentScanRow(scan: scan) {
                        viewModel.selectRecentScan(scan)
                        showingResults = true
                    }
                }
            }
        }
    }

    private func addScannedMedicationToProfile(_ medication: Medication) {
        let outcome = medicationStore.addOrActivateMedicationFromScan(medication)
        switch outcome {
        case .addedNew:
            addStatusMessage = "\(medication.name) was added to your active medication list."
        case .updatedExisting:
            addStatusMessage = "\(medication.name) is already in your profile and was marked active."
        }
        showingAddStatus = true
    }
}

// MARK: - Scan Mode Button

struct ScanModeButton: View {
    @Environment(\.appTheme) private var theme
    let mode: ScanMode
    let isSelected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: theme.spacing.sm) {
                Image(systemName: mode.icon)
                    .font(theme.typography.bodyStrong)
                    .foregroundStyle(isSelected ? .white : theme.colors.accentPrimary)

                Text(mode.rawValue)
                    .font(theme.typography.caption.weight(.semibold))
                    .foregroundStyle(isSelected ? .white : theme.colors.textPrimary)
            }
            .frame(maxWidth: .infinity)
            .frame(minHeight: 52)
            .background(
                RoundedRectangle(cornerRadius: 12)
                    .fill(isSelected ? theme.colors.accentPrimary : theme.colors.panelAlt)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 12)
                    .stroke(theme.colors.strokeHairline, lineWidth: isSelected ? 0 : 1)
            )
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Bottle Scan Content

struct BottleScanContent: View {
    let capturedImage: UIImage?
    let isProcessing: Bool
    let onTakePhoto: () -> Void
    let onChoosePhoto: () -> Void
    let onClear: () -> Void

    var body: some View {
        VStack(spacing: 20) {
            if let image = capturedImage {
                // Show captured image
                CapturedImageView(
                    image: image,
                    isProcessing: isProcessing,
                    processingText: "Reading medication label...",
                    onClear: onClear
                )
            } else {
                // Instructions and capture buttons
                InstructionHeader(
                    icon: "pill.fill",
                    title: "Scan Medication Bottle",
                    subtitle: "Take a clear photo of the medication label or prescription"
                )

                CaptureButtons(
                    onTakePhoto: onTakePhoto,
                    onChoosePhoto: onChoosePhoto
                )

                ScanTips(tips: [
                    "Hold the bottle steady with the label facing the camera",
                    "Ensure the prescription/NDC number is visible",
                    "Use good lighting to avoid glare",
                    "Include the medication name and dosage"
                ])
            }
        }
    }
}

// MARK: - Barcode Scan Content

struct BarcodeScanContent: View {
    @Environment(\.appTheme) private var theme
    let lastScannedCode: String?
    let isProcessing: Bool
    let onStartScan: () -> Void
    let onClear: () -> Void

    var body: some View {
        VStack(spacing: theme.spacing.lg) {
            if let code = lastScannedCode {
                PanelCard(altStyle: true) {
                    VStack(spacing: theme.spacing.md) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 50))
                            .foregroundStyle(SafetyLevel.ok.color)

                    Text("Code Scanned Successfully")
                            .font(theme.typography.headline)
                            .foregroundStyle(theme.colors.textPrimary)

                    Text(code)
                            .font(theme.typography.monoTime)
                            .foregroundStyle(theme.colors.textPrimary)
                        .padding()
                            .background(theme.colors.panel)
                        .cornerRadius(8)

                    if isProcessing {
                        ProgressView("Looking up medication...")
                    }

                        SecondaryButton(title: "Scan Another", icon: "arrow.clockwise") {
                        onClear()
                        }
                    }
                }
            } else {
                // Instructions and scan button
                InstructionHeader(
                    icon: "barcode.viewfinder",
                    title: "Scan Barcode or QR Code",
                    subtitle: "Point your camera at the barcode on the medication packaging"
                )

                PrimaryButton(title: "Start Scanning", icon: "camera.viewfinder") {
                    onStartScan()
                }

                ScanTips(tips: [
                    "Works with UPC, NDC, and QR codes",
                    "Hold steady until the code is recognized",
                    "Ensure good lighting and focus"
                ])
            }
        }
    }
}

// MARK: - Pill Scan Content

struct PillScanContent: View {
    let capturedImage: UIImage?
    let isProcessing: Bool
    let onTakePhoto: () -> Void
    let onChoosePhoto: () -> Void
    let onClear: () -> Void
    let onManualSearch: () -> Void

    var body: some View {
        VStack(spacing: 20) {
            if let image = capturedImage {
                // Show captured image
                CapturedImageView(
                    image: image,
                    isProcessing: isProcessing,
                    processingText: "Analyzing pill characteristics...",
                    onClear: onClear
                )
            } else {
                // Instructions and capture buttons
                InstructionHeader(
                    icon: "circle.fill",
                    title: "Identify Single Pill",
                    subtitle: "Take a photo of an unknown pill to identify it"
                )

                CaptureButtons(
                    onTakePhoto: onTakePhoto,
                    onChoosePhoto: onChoosePhoto
                )

                SecondaryButton(title: "Search by Description Instead", icon: "keyboard") {
                    onManualSearch()
                }

                ScanTips(tips: [
                    "Place pill on a plain white background",
                    "Use natural lighting for best results",
                    "Make sure any imprint/text is visible",
                    "Include a coin for size reference (optional)"
                ])
            }
        }
    }
}

// MARK: - Supporting Views

struct InstructionHeader: View {
    @Environment(\.appTheme) private var theme
    let icon: String
    let title: String
    let subtitle: String

    var body: some View {
        VStack(spacing: theme.spacing.sm) {
            Image(systemName: icon)
                .font(.system(size: 50))
                .foregroundStyle(theme.colors.accentPrimary)

            Text(title)
                .font(theme.typography.title)
                .foregroundStyle(theme.colors.textPrimary)

            Text(subtitle)
                .font(theme.typography.body)
                .foregroundStyle(theme.colors.textSecondary)
                .multilineTextAlignment(.center)

            if theme.isDark {
                ScannerSweepView()
                    .frame(height: 4)
                    .padding(.top, theme.spacing.xs)
            }
        }
        .padding(.vertical)
    }
}

struct CaptureButtons: View {
    @Environment(\.appTheme) private var theme
    let onTakePhoto: () -> Void
    let onChoosePhoto: () -> Void

    var body: some View {
        HStack(spacing: theme.spacing.md) {
            PrimaryButton(title: "Take Photo", icon: "camera.fill") {
                onTakePhoto()
            }

            SecondaryButton(title: "Choose Photo", icon: "photo.on.rectangle") {
                onChoosePhoto()
            }
        }
    }
}

private struct ScannerSweepView: View {
    @Environment(\.appTheme) private var theme
    @State private var offset: CGFloat = -220

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 8)
                    .fill(theme.colors.panelAlt)
                RoundedRectangle(cornerRadius: 8)
                    .fill(
                        LinearGradient(
                            colors: [
                                theme.colors.accentPrimary.opacity(0.0),
                                theme.colors.accentPrimary.opacity(0.45),
                                theme.colors.accentPrimary.opacity(0.0)
                            ],
                            startPoint: .leading,
                            endPoint: .trailing
                        )
                    )
                    .frame(width: 220)
                    .offset(x: offset)
            }
            .onAppear {
                offset = -220
                withAnimation(.linear(duration: 2.2).repeatForever(autoreverses: false)) {
                    offset = proxy.size.width + 220
                }
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}

struct CapturedImageView: View {
    @Environment(\.appTheme) private var theme
    let image: UIImage
    let isProcessing: Bool
    let processingText: String
    let onClear: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            Image(uiImage: image)
                .resizable()
                .scaledToFit()
                .frame(maxHeight: 250)
                .cornerRadius(12)
                .overlay(
                    RoundedRectangle(cornerRadius: 12)
                        .stroke(theme.colors.accentPrimary, lineWidth: 2)
                )

            if isProcessing {
                HStack(spacing: theme.spacing.sm) {
                    ProgressView()
                    Text(processingText)
                        .font(theme.typography.body)
                        .foregroundStyle(theme.colors.textSecondary)
                }
                .padding()
            }

            SecondaryButton(title: "Take New Photo", icon: "camera.rotate") {
                onClear()
            }
        }
    }
}

struct ScanTips: View {
    @Environment(\.appTheme) private var theme
    let tips: [String]

    var body: some View {
        PanelCard(altStyle: true) {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
            Text("Tips for Best Results")
                    .font(theme.typography.headline)
                    .foregroundStyle(theme.colors.textPrimary)

                ForEach(tips, id: \.self) { tip in
                    HStack(alignment: .top, spacing: theme.spacing.sm) {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(SafetyLevel.ok.color)
                            .font(theme.typography.caption)

                        Text(tip)
                            .font(theme.typography.supporting)
                            .foregroundStyle(theme.colors.textSecondary)
                    }
                }
            }
        }
    }
}

// MARK: - Recent Scan Row

struct RecentScanRow: View {
    @Environment(\.appTheme) private var theme
    let scan: RecentScan
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                // Thumbnail
                if let imageData = scan.thumbnailData,
                   let uiImage = UIImage(data: imageData) {
                    Image(uiImage: uiImage)
                        .resizable()
                        .scaledToFill()
                        .frame(width: 50, height: 50)
                        .cornerRadius(8)
                } else {
                    Image(systemName: scan.mode.icon)
                        .font(.title2)
                        .frame(width: 50, height: 50)
                        .background(theme.colors.panelAlt)
                        .foregroundStyle(theme.colors.accentPrimary)
                        .cornerRadius(8)
                }

                // Info
                VStack(alignment: .leading, spacing: 4) {
                    Text(scan.medicationName ?? "Unknown Medication")
                        .font(theme.typography.bodyStrong)
                        .foregroundStyle(theme.colors.textPrimary)

                    Text(scan.timestamp.formatted(date: .abbreviated, time: .shortened))
                        .font(theme.typography.supporting)
                        .foregroundStyle(theme.colors.textSecondary)
                }

                Spacer()

                // Status indicator
                Image(systemName: scan.wasSuccessful ? "checkmark.circle.fill" : "questionmark.circle")
                    .foregroundStyle(scan.wasSuccessful ? SafetyLevel.ok.color : SafetyLevel.caution.color)
            }
            .padding(.vertical, 8)
        }
        .buttonStyle(.plain)
    }
}

// MARK: - View Model

@MainActor
class MedicationScannerViewModel: ObservableObject {
    @Published var capturedImage: UIImage?
    @Published var selectedPhotoItem: PhotosPickerItem?
    @Published var lastScannedCode: String?
    @Published var scanResult: MedicationScanResult?
    @Published var scannedMedication: Medication?
    @Published var recentScans: [RecentScan] = []
    @Published var isProcessing = false
    @Published var showError = false
    @Published var errorMessage = ""
    @Published var showManualPillSearch = false

    private let apiService = APIService.shared
    private let pipelineUserIDKey = "scannerPipelineUserID"

    init() {
        loadRecentScans()

        // Watch for photo library selection
        Task {
            for await item in $selectedPhotoItem.values {
                if let item = item {
                    await loadPhoto(from: item)
                }
            }
        }
    }

    func loadPhoto(from item: PhotosPickerItem) async {
        do {
            if let data = try await item.loadTransferable(type: Data.self),
               let image = UIImage(data: data) {
                self.capturedImage = image
            }
        } catch {
            showError(message: "Failed to load photo")
        }
    }

    func processCapture(mode: ScanMode) {
        guard let image = capturedImage else { return }

        isProcessing = true

        Task {
            do {
                switch mode {
                case .bottle:
                    let result = try await apiService.scanMedicationBottle(image: image)
                    self.scanResult = result
                    self.scannedMedication = result.medication.map { self.createMedication(from: $0) }
                    addToRecentScans(result: result, mode: mode, image: image)
                    emitScanTelemetry(
                        eventType: "medication_bottle_scan_result",
                        mode: mode,
                        result: result,
                        image: image
                    )

                case .pill:
                    let result = try await apiService.identifyPillFromImage(image: image)
                    self.scanResult = result
                    self.scannedMedication = result.medication.map { self.createMedication(from: $0) }
                    addToRecentScans(result: result, mode: mode, image: image)
                    emitScanTelemetry(
                        eventType: "pill_scan_result",
                        mode: mode,
                        result: result,
                        image: image
                    )

                case .barcode:
                    break // Handled separately
                }
            } catch {
                showError(message: "Failed to process image: \(error.localizedDescription)")
            }
            self.isProcessing = false
        }
    }

    func processBarcode(_ code: String) {
        isProcessing = true

        Task {
            do {
                let result = try await apiService.lookupBarcode(code: code)
                self.scanResult = result
                self.scannedMedication = result.medication.map { self.createMedication(from: $0) }
                addToRecentScans(result: result, mode: .barcode, image: nil)
                emitScanTelemetry(
                    eventType: "barcode_scan_result",
                    mode: .barcode,
                    result: result,
                    image: nil,
                    barcode: code
                )
            } catch {
                showError(message: "Failed to lookup barcode: \(error.localizedDescription)")
            }
            self.isProcessing = false
        }
    }

    func clearCapture() {
        capturedImage = nil
        lastScannedCode = nil
        scanResult = nil
        scannedMedication = nil
        selectedPhotoItem = nil
    }

    func clearRecentScans() {
        recentScans.removeAll()
        saveRecentScans()
    }

    func selectRecentScan(_ scan: RecentScan) {
        // Reload the scan result
        if scan.resultData != nil {
            // Decode stored result
        }
    }

    private func addToRecentScans(result: MedicationScanResult, mode: ScanMode, image: UIImage?) {
        let scan = RecentScan(
            id: UUID(),
            mode: mode,
            medicationName: result.medication?.name,
            timestamp: Date(),
            wasSuccessful: result.identified,
            thumbnailData: image?.jpegData(compressionQuality: 0.3),
            resultData: nil
        )

        recentScans.insert(scan, at: 0)

        // Keep only last 20 scans
        if recentScans.count > 20 {
            recentScans = Array(recentScans.prefix(20))
        }

        saveRecentScans()
    }

    private func loadRecentScans() {
        if let data = UserDefaults.standard.data(forKey: "recentScans"),
           let scans = try? JSONDecoder().decode([RecentScan].self, from: data) {
            recentScans = scans
        }
    }

    private func saveRecentScans() {
        if let data = try? JSONEncoder().encode(recentScans) {
            UserDefaults.standard.set(data, forKey: "recentScans")
        }
    }

    private func showError(message: String) {
        errorMessage = message
        showError = true
    }

    func recordScanDecision(action: String, medicationName: String?) {
        var payload: [String: Any] = [
            "decision": action,
            "timestamp": Self.isoFormatter.string(from: Date())
        ]
        if let medicationName, !medicationName.isEmpty {
            payload["medication_name"] = medicationName
        }
        emitDataEvent(eventType: "scan_user_decision", payload: payload)
    }

    private func emitScanTelemetry(
        eventType: String,
        mode: ScanMode,
        result: MedicationScanResult,
        image: UIImage?,
        barcode: String? = nil
    ) {
        var payload: [String: Any] = [
            "scan_id": result.id.uuidString.lowercased(),
            "mode": mode.rawValue,
            "identified": result.identified,
            "confidence": result.confidence,
            "warnings": result.warnings,
            "timestamp": Self.isoFormatter.string(from: Date())
        ]

        if let barcode, !barcode.isEmpty {
            payload["barcode"] = barcode
        }

        if let medication = result.medication {
            var medicationPayload: [String: Any] = [
                "name": medication.name,
                "match_score": medication.matchScore
            ]
            if let genericName = medication.genericName, !genericName.isEmpty {
                medicationPayload["generic_name"] = genericName
            }
            if let manufacturer = medication.manufacturer, !manufacturer.isEmpty {
                medicationPayload["manufacturer"] = manufacturer
            }
            if let ndcCode = medication.ndcCode, !ndcCode.isEmpty {
                medicationPayload["ndc_code"] = ndcCode
            }
            if let strength = medication.strength, !strength.isEmpty {
                medicationPayload["strength"] = strength
            }
            if let form = medication.form, !form.isEmpty {
                medicationPayload["form"] = form
            }
            if let route = medication.route {
                medicationPayload["route"] = route.rawValue
            }
            if let deaSchedule = medication.deaSchedule, !deaSchedule.isEmpty {
                medicationPayload["dea_schedule"] = deaSchedule
            }
            payload["medication"] = medicationPayload
        }

        if let characteristics = result.pillCharacteristics {
            payload["pill_characteristics"] = [
                "primary_color": characteristics.primaryColor,
                "secondary_color": characteristics.secondaryColor ?? "",
                "shape": characteristics.shape,
                "size_mm": characteristics.sizeMM,
                "imprint_front": characteristics.imprintFront ?? "",
                "imprint_back": characteristics.imprintBack ?? "",
                "scoring": characteristics.scoring,
                "coating": characteristics.hasCoating,
                "specks": characteristics.hasSpecks
            ]
        }

        if let alternatives = result.alternativeMatches, !alternatives.isEmpty {
            payload["alternatives"] = alternatives.prefix(3).map { alt in
                var altPayload: [String: Any] = [
                    "name": alt.name,
                    "match_score": alt.matchScore
                ]
                if let ndcCode = alt.ndcCode, !ndcCode.isEmpty {
                    altPayload["ndc_code"] = ndcCode
                }
                if let strength = alt.strength, !strength.isEmpty {
                    altPayload["strength"] = strength
                }
                return altPayload
            }
        }

        if let image {
            let jpegData = image.jpegData(compressionQuality: 0.6)
            payload["has_image"] = jpegData != nil
            if let jpegData {
                payload["image_sha256"] = SHA256.hash(data: jpegData).map { String(format: "%02x", $0) }.joined()
                payload["image_size_bytes"] = jpegData.count
            }
        } else {
            payload["has_image"] = false
        }

        emitDataEvent(eventType: eventType, payload: payload)
    }

    private func emitDataEvent(eventType: String, payload: [String: Any]) {
        guard JSONSerialization.isValidJSONObject(payload) else { return }
        let userID = pipelineUserID()
        let apiService = self.apiService

        Task(priority: .utility) {
            _ = try? await apiService.ingestAppData(
                userID: userID,
                eventType: eventType,
                payload: payload
            )
        }
    }

    private func pipelineUserID() -> String {
        if let existing = UserDefaults.standard.string(forKey: pipelineUserIDKey), !existing.isEmpty {
            return existing
        }
        let generated = "scanner-\(UUID().uuidString.lowercased())"
        UserDefaults.standard.set(generated, forKey: pipelineUserIDKey)
        return generated
    }

    private func createMedication(from scanned: ScannedMedication) -> Medication {
        let (doseValue, doseUnit) = parseStrength(scanned.strength)

        return Medication(
            name: scanned.name,
            genericName: scanned.genericName ?? "",
            dosage: doseValue,
            dosageUnit: doseUnit,
            frequency: .daily,
            route: scanned.route ?? .oral,
            scheduledTimes: [Date()],
            indication: nil,
            isActive: true
        )
    }

    private func parseStrength(_ strength: String?) -> (String, DosageUnit) {
        guard let rawStrength = strength?.trimmingCharacters(in: .whitespacesAndNewlines), !rawStrength.isEmpty else {
            return ("1", .tablets)
        }

        let lowercased = rawStrength.lowercased()
        if lowercased.contains("mcg") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .mcg) }
        if lowercased.contains("mg") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .mg) }
        if lowercased.contains("ml") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .ml) }
        if lowercased.contains("g") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .g) }
        if lowercased.contains("unit") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .units) }
        if lowercased.contains("capsule") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .capsules) }
        if lowercased.contains("tablet") { return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .tablets) }

        return (extractNumericPrefix(from: rawStrength) ?? rawStrength, .tablets)
    }

    private func extractNumericPrefix(from value: String) -> String? {
        let allowed = CharacterSet(charactersIn: "0123456789.")
        let digits = value.unicodeScalars.prefix { allowed.contains($0) }
        let parsed = String(String.UnicodeScalarView(digits))
        return parsed.isEmpty ? nil : parsed
    }

    private static let isoFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()
}

// MARK: - Data Models

struct RecentScan: Identifiable, Codable {
    let id: UUID
    let mode: ScanMode
    let medicationName: String?
    let timestamp: Date
    let wasSuccessful: Bool
    let thumbnailData: Data?
    let resultData: Data?
}

struct MedicationScanResult: Identifiable {
    let id = UUID()
    let identified: Bool
    let medication: ScannedMedication?
    let confidence: Double
    let rawData: [String: Any]?
    let warnings: [String]
    let interactions: [DrugInteraction]?

    // For pill identification
    let pillCharacteristics: PillCharacteristics?
    let alternativeMatches: [ScannedMedication]?
}

struct ScannedMedication: Identifiable {
    let id = UUID()
    let name: String
    let genericName: String?
    let manufacturer: String?
    let ndcCode: String?
    let strength: String?
    let form: String?
    let route: AdministrationRoute?
    let imageURL: URL?
    let deaSchedule: String?
    let matchScore: Double
}

// MARK: - Camera Capture View

struct CameraCapture: UIViewControllerRepresentable {
    @Binding var capturedImage: UIImage?
    let scanMode: ScanMode
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator

        // Configure camera overlay based on mode
        if scanMode == .pill {
            picker.cameraOverlayView = createPillOverlay()
        }

        return picker
    }

    func updateUIViewController(_ uiViewController: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(self)
    }

    private func createPillOverlay() -> UIView {
        let overlay = UIView(frame: CGRect(x: 0, y: 0, width: UIScreen.main.bounds.width, height: UIScreen.main.bounds.height))
        overlay.backgroundColor = .clear
        overlay.isUserInteractionEnabled = false

        // Add circular guide for pill placement
        let guideSize: CGFloat = 200
        let guide = UIView(frame: CGRect(
            x: (overlay.bounds.width - guideSize) / 2,
            y: (overlay.bounds.height - guideSize) / 2 - 50,
            width: guideSize,
            height: guideSize
        ))
        guide.layer.borderColor = UIColor.white.cgColor
        guide.layer.borderWidth = 2
        guide.layer.cornerRadius = guideSize / 2
        guide.backgroundColor = .clear
        overlay.addSubview(guide)

        // Add instruction label
        let label = UILabel()
        label.text = "Center pill within the circle"
        label.textColor = .white
        label.font = .systemFont(ofSize: 16, weight: .medium)
        label.textAlignment = .center
        label.frame = CGRect(
            x: 20,
            y: guide.frame.maxY + 20,
            width: overlay.bounds.width - 40,
            height: 30
        )
        overlay.addSubview(label)

        return overlay
    }

    class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let parent: CameraCapture

        init(_ parent: CameraCapture) {
            self.parent = parent
        }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage {
                parent.capturedImage = image
            }
            parent.dismiss()
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
            parent.dismiss()
        }
    }
}

// MARK: - Barcode Scanner View

struct BarcodeScannerView: UIViewControllerRepresentable {
    @Binding var scannedCode: String?
    let onCodeScanned: (String) -> Void
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> BarcodeScannerViewController {
        let scanner = BarcodeScannerViewController()
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(_ uiViewController: BarcodeScannerViewController, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(self)
    }

    class Coordinator: NSObject, BarcodeScannerDelegate {
        let parent: BarcodeScannerView

        init(_ parent: BarcodeScannerView) {
            self.parent = parent
        }

        func didScanCode(_ code: String) {
            parent.scannedCode = code
            parent.onCodeScanned(code)
        }

        func didCancel() {
            parent.dismiss()
        }
    }
}

protocol BarcodeScannerDelegate: AnyObject {
    func didScanCode(_ code: String)
    func didCancel()
}

class BarcodeScannerViewController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    weak var delegate: BarcodeScannerDelegate?

    private var captureSession: AVCaptureSession?
    private var previewLayer: AVCaptureVideoPreviewLayer?
    private var hasScanned = false

    override func viewDidLoad() {
        super.viewDidLoad()
        setupCamera()
        setupUI()
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        startScanning()
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        stopScanning()
    }

    private func setupCamera() {
        let session = AVCaptureSession()

        guard let device = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: device) else {
            return
        }

        if session.canAddInput(input) {
            session.addInput(input)
        }

        let output = AVCaptureMetadataOutput()
        if session.canAddOutput(output) {
            session.addOutput(output)
            output.setMetadataObjectsDelegate(self, queue: .main)
            output.metadataObjectTypes = [.ean8, .ean13, .upce, .code128, .code39, .qr, .dataMatrix]
        }

        captureSession = session

        let preview = AVCaptureVideoPreviewLayer(session: session)
        preview.videoGravity = .resizeAspectFill
        preview.frame = view.bounds
        view.layer.addSublayer(preview)
        previewLayer = preview
    }

    private func setupUI() {
        // Add scanning frame overlay
        let frameView = UIView()
        frameView.layer.borderColor = UIColor.green.cgColor
        frameView.layer.borderWidth = 3
        frameView.layer.cornerRadius = 12
        frameView.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(frameView)

        NSLayoutConstraint.activate([
            frameView.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            frameView.centerYAnchor.constraint(equalTo: view.centerYAnchor, constant: -50),
            frameView.widthAnchor.constraint(equalToConstant: 280),
            frameView.heightAnchor.constraint(equalToConstant: 150)
        ])

        // Add instruction label
        let label = UILabel()
        label.text = "Align barcode within the frame"
        label.textColor = .white
        label.font = .systemFont(ofSize: 16, weight: .medium)
        label.textAlignment = .center
        label.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(label)

        NSLayoutConstraint.activate([
            label.topAnchor.constraint(equalTo: frameView.bottomAnchor, constant: 20),
            label.centerXAnchor.constraint(equalTo: view.centerXAnchor)
        ])

        // Add cancel button
        let cancelButton = UIButton(type: .system)
        cancelButton.setTitle("Cancel", for: .normal)
        cancelButton.setTitleColor(.white, for: .normal)
        cancelButton.titleLabel?.font = .systemFont(ofSize: 18, weight: .medium)
        cancelButton.addTarget(self, action: #selector(cancelTapped), for: .touchUpInside)
        cancelButton.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(cancelButton)

        NSLayoutConstraint.activate([
            cancelButton.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -20),
            cancelButton.centerXAnchor.constraint(equalTo: view.centerXAnchor)
        ])
    }

    @objc private func cancelTapped() {
        delegate?.didCancel()
    }

    private func startScanning() {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.captureSession?.startRunning()
        }
    }

    private func stopScanning() {
        captureSession?.stopRunning()
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard !hasScanned,
              let metadataObject = metadataObjects.first,
              let readableObject = metadataObject as? AVMetadataMachineReadableCodeObject,
              let stringValue = readableObject.stringValue else {
            return
        }

        hasScanned = true

        // Haptic feedback
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()

        // Flash the screen to indicate success
        let flashView = UIView(frame: view.bounds)
        flashView.backgroundColor = .white
        flashView.alpha = 0
        view.addSubview(flashView)

        UIView.animate(withDuration: 0.1, animations: {
            flashView.alpha = 0.5
        }) { _ in
            UIView.animate(withDuration: 0.1) {
                flashView.alpha = 0
            } completion: { _ in
                flashView.removeFromSuperview()
                self.delegate?.didScanCode(stringValue)
            }
        }
    }
}

// MARK: - Scan Results View

struct ScanResultsView: View {
    @Environment(\.appTheme) private var theme
    let result: MedicationScanResult
    let onAddMedication: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    StatusCard(
                        title: "Verification Result",
                        level: resultStatusLevel,
                        message: resultStatusMessage
                    )

                    // Confidence indicator
                    confidenceSection

                    // Main result
                    if let medication = result.medication {
                        medicationSection(medication)
                    } else {
                        noMatchSection
                    }

                    // Pill characteristics (if available)
                    if let characteristics = result.pillCharacteristics {
                        pillCharacteristicsSection(characteristics)
                    }

                    // Warnings
                    if !result.warnings.isEmpty {
                        warningsSection
                    }

                    // Drug interactions
                    if let interactions = result.interactions, !interactions.isEmpty {
                        interactionsSection(interactions)
                    }

                    // Alternative matches
                    if let alternatives = result.alternativeMatches, !alternatives.isEmpty {
                        alternativesSection(alternatives)
                    }

                    // Action buttons
                    actionButtons

                    // Disclaimer
                    disclaimerSection
                }
                .padding()
            }
            .background(theme.colors.bgPrimary.ignoresSafeArea())
            .navigationTitle("Scan Results")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Done") {
                        dismiss()
                    }
                }
            }
        }
    }

    private var confidenceSection: some View {
        PanelCard {
            VStack(spacing: theme.spacing.sm) {
                ZStack {
                    Circle()
                        .stroke(theme.colors.divider, lineWidth: 10)
                        .frame(width: 100, height: 100)

                    Circle()
                        .trim(from: 0, to: max(0.0, min(1.0, result.confidence)))
                        .stroke(resultStatusLevel.color, style: StrokeStyle(lineWidth: 10, lineCap: .round))
                        .frame(width: 100, height: 100)
                        .rotationEffect(.degrees(-90))

                    Text("\(Int(result.confidence * 100))%")
                        .font(theme.typography.title.weight(.bold))
                        .foregroundStyle(theme.colors.textPrimary)
                }

                HStack(spacing: theme.spacing.sm) {
                    StatusBadge(level: resultStatusLevel)
                    Text(result.identified ? "Medication identified" : "Unable to identify")
                        .font(theme.typography.supporting)
                        .foregroundStyle(theme.colors.textSecondary)
                }
            }
        }
    }

    private var resultStatusLevel: SafetyLevel {
        if !result.identified {
            return .caution
        }
        if result.confidence >= 0.85 {
            return .ok
        }
        if result.confidence >= 0.55 {
            return .info
        }
        return .caution
    }

    private var resultStatusMessage: String {
        if !result.identified {
            return "Unable to confidently identify. Re-scan in better lighting, then consult your physician or pharmacist. Never take medication that is not prescribed to you."
        }
        if result.confidence >= 0.85 {
            return "Identification confidence is high. Confirm details before adding to active medications."
        }
        return "Potential match found. Review imprint, strength, and warnings before saving."
    }

    private func medicationSection(_ medication: ScannedMedication) -> some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                HStack {
                    Image(systemName: SafetyLevel.ok.icon)
                        .foregroundStyle(SafetyLevel.ok.color)
                    Text("Match Found")
                        .font(theme.typography.headline)
                        .foregroundStyle(theme.colors.textPrimary)
                    Spacer()
                    StatusBadge(level: .ok)
                }

                VStack(alignment: .leading, spacing: theme.spacing.sm) {
                    Text(medication.name)
                        .font(theme.typography.title.weight(.bold))
                        .foregroundStyle(theme.colors.textPrimary)

                    if let generic = medication.genericName, !generic.isEmpty {
                        Text(generic)
                            .font(theme.typography.body)
                            .foregroundStyle(theme.colors.textSecondary)
                    }

                    Divider()

                    if let strength = medication.strength {
                        ScanDetailRow(label: "Strength", value: strength)
                    }

                    if let manufacturer = medication.manufacturer {
                        ScanDetailRow(label: "Manufacturer", value: manufacturer)
                    }

                    if let ndc = medication.ndcCode {
                        ScanDetailRow(label: "NDC Code", value: ndc)
                    }

                    if let form = medication.form {
                        ScanDetailRow(label: "Form", value: form)
                    }

                    if let schedule = medication.deaSchedule {
                        StatusCard(
                            title: "Controlled Substance",
                            level: .caution,
                            message: "Schedule \(schedule). Confirm handling and refill requirements with pharmacist."
                        )
                    }
                }
            }
        }
    }

    private var noMatchSection: some View {
        StatusCard(
            title: "Could Not Identify",
            level: .major,
            message: "Try a clearer image in brighter lighting, then consult your physician or pharmacist. Never take medication that is not prescribed to you."
        )
    }

    private func pillCharacteristicsSection(_ characteristics: PillCharacteristics) -> some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                Text("Detected Characteristics")
                    .font(theme.typography.headline)
                    .foregroundStyle(theme.colors.textPrimary)

                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: theme.spacing.sm) {
                    ScanCharacteristicCard(icon: "paintpalette", label: "Color", value: characteristics.primaryColor.capitalized)
                    ScanCharacteristicCard(icon: "circle", label: "Shape", value: characteristics.shape.capitalized)
                    ScanCharacteristicCard(icon: "ruler", label: "Size", value: "\(characteristics.sizeMM) mm")
                    ScanCharacteristicCard(icon: "textformat.abc", label: "Imprint", value: characteristics.imprintFront ?? "None")
                }
            }
        }
    }

    private var warningsSection: some View {
        StatusCard(
            title: "Warnings",
            level: .caution,
            message: result.warnings.joined(separator: " ")
        )
    }

    private func interactionsSection(_ interactions: [DrugInteraction]) -> some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                HStack {
                    Image(systemName: SafetyLevel.major.icon)
                        .foregroundStyle(SafetyLevel.major.color)
                    Text("Potential Interactions")
                        .font(theme.typography.headline)
                        .foregroundStyle(theme.colors.textPrimary)
                }

                ForEach(interactions) { interaction in
                    VStack(alignment: .leading, spacing: theme.spacing.xs) {
                        HStack {
                            StatusBadge(level: interactionSeverityLevel(interaction.severity))
                            Text("\(interaction.drug1Name) + \(interaction.drug2Name)")
                                .font(theme.typography.bodyStrong)
                                .foregroundStyle(theme.colors.textPrimary)
                        }

                        Text(interaction.description)
                            .font(theme.typography.supporting)
                            .foregroundStyle(theme.colors.textSecondary)
                    }

                    if interaction.id != interactions.last?.id {
                        Divider()
                    }
                }
            }
        }
    }

    private func alternativesSection(_ alternatives: [ScannedMedication]) -> some View {
        PanelCard(altStyle: true) {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                Text("Other Possible Matches")
                    .font(theme.typography.headline)
                    .foregroundStyle(theme.colors.textPrimary)

                ForEach(alternatives) { med in
                    HStack {
                        VStack(alignment: .leading, spacing: theme.spacing.xs) {
                            Text(med.name)
                                .font(theme.typography.bodyStrong)
                                .foregroundStyle(theme.colors.textPrimary)

                            if let strength = med.strength {
                                Text(strength)
                                    .font(theme.typography.supporting)
                                    .foregroundStyle(theme.colors.textSecondary)
                            }
                        }

                        Spacer()

                        Text("\(Int(med.matchScore * 100))%")
                            .font(theme.typography.caption.weight(.semibold))
                            .padding(.horizontal, theme.spacing.sm)
                            .padding(.vertical, theme.spacing.xs)
                            .background(theme.colors.panel)
                            .foregroundStyle(theme.colors.textPrimary)
                            .clipShape(Capsule())
                    }
                }
            }
        }
    }

    private var actionButtons: some View {
        VStack(spacing: theme.spacing.sm) {
            if result.identified {
                PrimaryButton(title: "Add to My Medications", icon: "plus.circle.fill") {
                    onAddMedication()
                }
            }

            SecondaryButton(title: "Share with Healthcare Provider", icon: "square.and.arrow.up") {
                // Share result
            }
        }
    }

    private var disclaimerSection: some View {
        StatusCard(
            title: "Important Disclaimer",
            level: .info,
            message: "This identification is informational only. Always verify with a pharmacist or clinician before taking medication."
        )
    }

    private func interactionSeverityLevel(_ severity: DrugInteraction.Severity) -> SafetyLevel {
        switch severity {
        case .minor:
            return .info
        case .moderate:
            return .caution
        case .major, .contraindicated:
            return .major
        }
    }
}

private struct ScanDetailRow: View {
    @Environment(\.appTheme) private var theme

    let label: String
    let value: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: theme.spacing.sm) {
            Text(label)
                .font(theme.typography.supporting)
                .foregroundStyle(theme.colors.textSecondary)
            Spacer()
            Text(value)
                .font(theme.typography.bodyStrong)
                .foregroundStyle(theme.colors.textPrimary)
                .multilineTextAlignment(.trailing)
        }
    }
}

private struct ScanCharacteristicCard: View {
    @Environment(\.appTheme) private var theme

    let icon: String
    let label: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: theme.spacing.xs) {
            HStack(spacing: theme.spacing.xs) {
                Image(systemName: icon)
                    .foregroundStyle(theme.colors.accentPrimary)
                Text(label)
                    .font(theme.typography.caption)
                    .foregroundStyle(theme.colors.textSecondary)
            }

            Text(value)
                .font(theme.typography.bodyStrong)
                .foregroundStyle(theme.colors.textPrimary)
                .lineLimit(2)
        }
        .padding(theme.spacing.sm)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(theme.colors.panelAlt)
        .overlay(
            RoundedRectangle(cornerRadius: 10)
                .stroke(theme.colors.strokeHairline, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}

// MARK: - Add Medication View

struct AddMedicationView: View {
    let preFilled: Medication?
    @EnvironmentObject var medicationStore: MedicationStore
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var genericName = ""
    @State private var dosage = ""
    @State private var dosageUnit: DosageUnit = .mg
    @State private var frequency: MedicationFrequency = .daily
    @State private var route: AdministrationRoute = .oral
    @State private var scheduledTime = Date()
    @State private var asNeeded = false
    @State private var indication = ""
    @State private var isActive = true

    var body: some View {
        NavigationStack {
            Form {
                Section("Medication Details") {
                    TextField("Name", text: $name)
                    TextField("Generic Name", text: $genericName)

                    HStack {
                        TextField("Dosage", text: $dosage)
                            .keyboardType(.decimalPad)

                        Picker("Unit", selection: $dosageUnit) {
                            ForEach(DosageUnit.allCases, id: \.self) { unit in
                                Text(unit.displayName).tag(unit)
                            }
                        }
                    }

                    Picker("Route", selection: $route) {
                        ForEach(AdministrationRoute.allCases, id: \.self) { route in
                            Text(route.rawValue).tag(route)
                        }
                    }
                }

                Section("Schedule") {
                    Picker("Frequency", selection: $frequency) {
                        ForEach(MedicationFrequency.allCases, id: \.self) { freq in
                            Text(freq.rawValue).tag(freq)
                        }
                    }

                    DatePicker("Primary Time", selection: $scheduledTime, displayedComponents: .hourAndMinute)
                    Toggle("As Needed", isOn: $asNeeded)
                    Toggle("Active", isOn: $isActive)
                }

                Section("Clinical Notes") {
                    TextField("Indication (optional)", text: $indication)
                }
            }
            .navigationTitle("Add Medication")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("Cancel") {
                        dismiss()
                    }
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button("Save") {
                        let medication = buildMedication()
                        medicationStore.addMedication(medication)
                        dismiss()
                    }
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                              dosage.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .onAppear {
                applyPrefillIfAvailable()
            }
        }
    }

    private func applyPrefillIfAvailable() {
        guard let preFilled else { return }
        name = preFilled.name
        genericName = preFilled.genericName
        dosage = preFilled.dosage
        dosageUnit = preFilled.dosageUnit
        frequency = preFilled.frequency
        route = preFilled.route
        scheduledTime = preFilled.scheduledTimes.first ?? Date()
        asNeeded = preFilled.asNeeded
        indication = preFilled.indication ?? ""
        isActive = preFilled.isActive
    }

    private func buildMedication() -> Medication {
        Medication(
            name: name.trimmingCharacters(in: .whitespacesAndNewlines),
            genericName: genericName.trimmingCharacters(in: .whitespacesAndNewlines),
            dosage: dosage.trimmingCharacters(in: .whitespacesAndNewlines),
            dosageUnit: dosageUnit,
            frequency: frequency,
            route: route,
            scheduledTimes: [scheduledTime],
            asNeeded: asNeeded,
            indication: indication.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : indication.trimmingCharacters(in: .whitespacesAndNewlines),
            isActive: isActive
        )
    }
}

// MARK: - API Service Extensions

extension APIService {
    func scanMedicationBottle(image: UIImage) async throws -> MedicationScanResult {
        guard let imageData = image.jpegData(compressionQuality: 0.8) else {
            throw APIError.invalidData
        }

        let base64Image = imageData.base64EncodedString()
        let endpoint = "/api/v1/medications/scan/bottle"
        let body: [String: Any] = ["image_base64": base64Image]

        let response: BottleScanResponse = try await post(endpoint: endpoint, body: body)

        return MedicationScanResult(
            identified: response.identified,
            medication: response.medication.map { med in
                ScannedMedication(
                    name: med.name,
                    genericName: med.genericName,
                    manufacturer: med.manufacturer,
                    ndcCode: med.ndcCode,
                    strength: med.strength,
                    form: med.form,
                    route: AdministrationRoute(rawValue: med.route ?? "Oral"),
                    imageURL: med.imageURL.flatMap { URL(string: $0) },
                    deaSchedule: med.deaSchedule,
                    matchScore: med.confidence
                )
            },
            confidence: response.confidence,
            rawData: nil,
            warnings: response.warnings,
            interactions: nil,
            pillCharacteristics: nil,
            alternativeMatches: nil
        )
    }

    func identifyPillFromImage(image: UIImage) async throws -> MedicationScanResult {
        guard let imageData = image.jpegData(compressionQuality: 0.8) else {
            throw APIError.invalidData
        }

        let base64Image = imageData.base64EncodedString()
        let endpoint = "/api/v1/pills/identify"
        let body: [String: Any] = ["image_base64": base64Image]

        let response: PillIdentificationAPIResponse = try await post(endpoint: endpoint, body: body)

        return MedicationScanResult(
            identified: response.identified,
            medication: response.primaryMatch.map { match in
                ScannedMedication(
                    name: match.drugName,
                    genericName: match.genericName,
                    manufacturer: match.manufacturer,
                    ndcCode: match.ndcCode,
                    strength: match.strength,
                    form: match.shape,
                    route: .oral,
                    imageURL: match.imageURL.flatMap { URL(string: $0) },
                    deaSchedule: match.deaSchedule,
                    matchScore: match.matchScore
                )
            },
            confidence: response.confidence,
            rawData: nil,
            warnings: response.warnings,
            interactions: nil,
            pillCharacteristics: PillCharacteristics(
                primaryColor: response.characteristics.primaryColor,
                secondaryColor: response.characteristics.secondaryColor,
                shape: response.characteristics.shape,
                sizeMM: response.characteristics.sizeMM,
                imprintFront: response.characteristics.imprintFront,
                imprintBack: response.characteristics.imprintBack,
                scoring: response.characteristics.scoring,
                hasCoating: response.characteristics.hasCoating,
                hasSpecks: response.characteristics.hasSpecks
            ),
            alternativeMatches: response.alternativeMatches.map { match in
                ScannedMedication(
                    name: match.drugName,
                    genericName: match.genericName,
                    manufacturer: match.manufacturer,
                    ndcCode: match.ndcCode,
                    strength: match.strength,
                    form: match.shape,
                    route: .oral,
                    imageURL: match.imageURL.flatMap { URL(string: $0) },
                    deaSchedule: match.deaSchedule,
                    matchScore: match.matchScore
                )
            }
        )
    }

    func lookupBarcode(code: String) async throws -> MedicationScanResult {
        let endpoint = "/api/v1/medications/lookup/barcode"
        let body: [String: Any] = ["barcode": code]

        let response: BarcodeLookupResponse = try await post(endpoint: endpoint, body: body)

        return MedicationScanResult(
            identified: response.found,
            medication: response.medication.map { med in
                ScannedMedication(
                    name: med.name,
                    genericName: med.genericName,
                    manufacturer: med.manufacturer,
                    ndcCode: med.ndcCode,
                    strength: med.strength,
                    form: med.form,
                    route: AdministrationRoute(rawValue: med.route ?? "Oral"),
                    imageURL: med.imageURL.flatMap { URL(string: $0) },
                    deaSchedule: med.deaSchedule,
                    matchScore: 1.0
                )
            },
            confidence: response.found ? 1.0 : 0.0,
            rawData: nil,
            warnings: response.warnings ?? [],
            interactions: nil,
            pillCharacteristics: nil,
            alternativeMatches: nil
        )
    }
}

// MARK: - API Response Types

struct BottleScanResponse: Codable {
    let identified: Bool
    let medication: MedicationResponse?
    let confidence: Double
    let warnings: [String]
    let rawText: String?

    enum CodingKeys: String, CodingKey {
        case identified
        case medication
        case confidence
        case warnings
        case rawText = "raw_text"
    }
}

struct MedicationResponse: Codable {
    let name: String
    let genericName: String?
    let manufacturer: String?
    let ndcCode: String?
    let strength: String?
    let form: String?
    let route: String?
    let imageURL: String?
    let deaSchedule: String?
    let confidence: Double

    enum CodingKeys: String, CodingKey {
        case name
        case genericName = "generic_name"
        case manufacturer
        case ndcCode = "ndc_code"
        case strength
        case form
        case route
        case imageURL = "image_url"
        case deaSchedule = "dea_schedule"
        case confidence
    }
}

struct BarcodeLookupResponse: Codable {
    let found: Bool
    let medication: MedicationResponse?
    let warnings: [String]?
}

// MARK: - Preview

struct MedicationScannerView_Previews: PreviewProvider {
    static var previews: some View {
        MedicationScannerView()
            .environmentObject(MedicationStore())
            .environmentObject(VoiceAssistantManager())
    }
}
