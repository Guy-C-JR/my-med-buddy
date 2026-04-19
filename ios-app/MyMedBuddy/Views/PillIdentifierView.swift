/*
 Pill Identifier View
 Camera-based pill identification using size, color, shape, and imprint analysis.
*/

import SwiftUI
import AVFoundation
import PhotosUI

// MARK: - Pill Identifier View

struct PillIdentifierView: View {
    @StateObject private var viewModel = PillIdentifierViewModel()
    @State private var showingCamera = false
    @State private var showingPhotoLibrary = false
    @State private var showingResults = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 24) {
                    // Header
                    headerSection

                    // Image capture section
                    imageCaptureSection

                    // Tips for better identification
                    tipsSection

                    // Manual input option
                    manualInputSection
                }
                .padding()
            }
            .navigationTitle("Pill Identifier")
            .sheet(isPresented: $showingCamera) {
                PillCameraView(capturedImage: $viewModel.capturedImage)
            }
            .sheet(isPresented: $showingResults) {
                if let result = viewModel.identificationResult {
                    PillResultsView(result: result)
                }
            }
            .photosPicker(isPresented: $showingPhotoLibrary,
                         selection: $viewModel.selectedPhotoItem,
                         matching: .images)
            .onChange(of: viewModel.capturedImage) { _, newImage in
                if newImage != nil {
                    viewModel.identifyPill()
                }
            }
            .onChange(of: viewModel.identificationResult?.id) { _, resultID in
                if resultID != nil {
                    showingResults = true
                }
            }
        }
    }

    // MARK: - Header Section

    private var headerSection: some View {
        VStack(spacing: 12) {
            Image(systemName: "pill.circle.fill")
                .font(.system(size: 60))
                .foregroundStyle(.blue.gradient)

            Text("Identify Unknown Pills")
                .font(.title2.bold())

            Text("Take a photo of a pill to identify it by color, shape, size, and imprint")
                .font(.subheadline)
                .foregroundColor(.secondary)
                .multilineTextAlignment(.center)
        }
        .padding(.vertical)
    }

    // MARK: - Image Capture Section

    private var imageCaptureSection: some View {
        VStack(spacing: 16) {
            if let image = viewModel.capturedImage {
                // Show captured image
                Image(uiImage: image)
                    .resizable()
                    .scaledToFit()
                    .frame(maxHeight: 250)
                    .cornerRadius(12)
                    .overlay(
                        RoundedRectangle(cornerRadius: 12)
                            .stroke(Color.blue, lineWidth: 2)
                    )

                if viewModel.isProcessing {
                    ProgressView("Analyzing pill...")
                        .padding()
                }

                Button("Take New Photo") {
                    viewModel.clearImage()
                }
                .buttonStyle(.bordered)
            } else {
                // Capture buttons
                HStack(spacing: 20) {
                    Button {
                        showingCamera = true
                    } label: {
                        VStack(spacing: 8) {
                            Image(systemName: "camera.fill")
                                .font(.largeTitle)
                            Text("Take Photo")
                                .font(.headline)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 30)
                        .background(Color.blue.opacity(0.1))
                        .cornerRadius(12)
                    }
                    .buttonStyle(.plain)

                    Button {
                        showingPhotoLibrary = true
                    } label: {
                        VStack(spacing: 8) {
                            Image(systemName: "photo.on.rectangle")
                                .font(.largeTitle)
                            Text("Choose Photo")
                                .font(.headline)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 30)
                        .background(Color.green.opacity(0.1))
                        .cornerRadius(12)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    // MARK: - Tips Section

    private var tipsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Tips for Best Results")
                .font(.headline)

            VStack(alignment: .leading, spacing: 8) {
                TipRow(icon: "sun.max", text: "Use good lighting - natural light works best")
                TipRow(icon: "square.dashed", text: "Place pill on plain white background")
                TipRow(icon: "arrow.up.left.and.arrow.down.right", text: "Fill the frame with the pill")
                TipRow(icon: "textformat.abc", text: "Make sure imprint is visible and in focus")
                TipRow(icon: "ruler", text: "Include a coin for size reference (optional)")
            }
        }
        .padding()
        .background(Color(.secondarySystemBackground))
        .cornerRadius(12)
    }

    // MARK: - Manual Input Section

    private var manualInputSection: some View {
        NavigationLink {
            ManualPillSearchView()
        } label: {
            HStack {
                Image(systemName: "keyboard")
                    .foregroundColor(.blue)
                Text("Search by Description Instead")
                    .foregroundColor(.primary)
                Spacer()
                Image(systemName: "chevron.right")
                    .foregroundColor(.secondary)
            }
            .padding()
            .background(Color(.secondarySystemBackground))
            .cornerRadius(12)
        }
    }
}

// MARK: - Tip Row

struct TipRow: View {
    let icon: String
    let text: String

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .foregroundColor(.blue)
                .frame(width: 24)
            Text(text)
                .font(.subheadline)
                .foregroundColor(.secondary)
        }
    }
}

// MARK: - View Model

@MainActor
class PillIdentifierViewModel: ObservableObject {
    @Published var capturedImage: UIImage?
    @Published var selectedPhotoItem: PhotosPickerItem?
    @Published var identificationResult: PillIdentificationResult?
    @Published var isProcessing = false
    @Published var errorMessage: String?

    private let apiService = APIService.shared

    init() {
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
            self.errorMessage = "Failed to load photo"
        }
    }

    func identifyPill() {
        guard let image = capturedImage else { return }

        isProcessing = true
        errorMessage = nil

        Task {
            do {
                let result = try await apiService.identifyPill(image: image)
                self.identificationResult = result
            } catch {
                self.errorMessage = "Failed to identify pill: \(error.localizedDescription)"
            }
            self.isProcessing = false
        }
    }

    func clearImage() {
        capturedImage = nil
        identificationResult = nil
        selectedPhotoItem = nil
    }
}

// MARK: - Pill Identification Result Model

struct PillIdentificationResult: Identifiable {
    let id = UUID()
    let identified: Bool
    let primaryMatch: PillMatch?
    let alternativeMatches: [PillMatch]
    let extractedCharacteristics: PillCharacteristics
    let warnings: [String]
    let confidence: Double
}

struct PillMatch: Identifiable {
    let id = UUID()
    let ndcCode: String
    let drugName: String
    let genericName: String
    let manufacturer: String
    let strength: String
    let imprint: String
    let color: String
    let shape: String
    let sizeMM: Double
    let imageURL: URL?
    let deaSchedule: String?
    let matchScore: Double
}

struct PillCharacteristics {
    let primaryColor: String
    let secondaryColor: String?
    let shape: String
    let sizeMM: Double
    let imprintFront: String?
    let imprintBack: String?
    let scoring: String
    let hasCoating: Bool
    let hasSpecks: Bool
}

// MARK: - Results View

struct PillResultsView: View {
    let result: PillIdentificationResult
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    // Confidence indicator
                    confidenceSection

                    // Primary match
                    if let match = result.primaryMatch {
                        primaryMatchSection(match)
                    } else {
                        noMatchSection
                    }

                    // Warnings
                    if !result.warnings.isEmpty {
                        warningsSection
                    }

                    // Extracted characteristics
                    characteristicsSection

                    // Alternative matches
                    if !result.alternativeMatches.isEmpty {
                        alternativeMatchesSection
                    }

                    // Disclaimer
                    disclaimerSection
                }
                .padding()
            }
            .navigationTitle("Identification Results")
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
        VStack(spacing: 8) {
            ZStack {
                Circle()
                    .stroke(Color.gray.opacity(0.2), lineWidth: 10)
                    .frame(width: 100, height: 100)

                Circle()
                    .trim(from: 0, to: result.confidence)
                    .stroke(confidenceColor, style: StrokeStyle(lineWidth: 10, lineCap: .round))
                    .frame(width: 100, height: 100)
                    .rotationEffect(.degrees(-90))

                Text("\(Int(result.confidence * 100))%")
                    .font(.title2.bold())
            }

            Text(confidenceText)
                .font(.subheadline)
                .foregroundColor(.secondary)
        }
        .padding()
    }

    private var confidenceColor: Color {
        if result.confidence >= 0.8 { return .green }
        if result.confidence >= 0.5 { return .orange }
        return .red
    }

    private var confidenceText: String {
        if result.confidence >= 0.8 { return "High confidence match" }
        if result.confidence >= 0.5 { return "Possible match - verify with pharmacist" }
        return "Low confidence - verification required"
    }

    private func primaryMatchSection(_ match: PillMatch) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundColor(.green)
                Text("Best Match")
                    .font(.headline)
            }

            VStack(alignment: .leading, spacing: 8) {
                Text(match.drugName)
                    .font(.title3.bold())

                Text(match.genericName)
                    .font(.subheadline)
                    .foregroundColor(.secondary)

                Divider()

                DetailRow(label: "Strength", value: match.strength)
                DetailRow(label: "Manufacturer", value: match.manufacturer)
                DetailRow(label: "Imprint", value: match.imprint)
                DetailRow(label: "NDC Code", value: match.ndcCode)

                if let schedule = match.deaSchedule {
                    HStack {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundColor(.orange)
                        Text("Controlled Substance - Schedule \(schedule)")
                            .font(.subheadline)
                            .foregroundColor(.orange)
                    }
                    .padding(.top, 4)
                }
            }
        }
        .padding()
        .background(Color(.secondarySystemBackground))
        .cornerRadius(12)
    }

    private var noMatchSection: some View {
        VStack(spacing: 12) {
            Image(systemName: "questionmark.circle")
                .font(.largeTitle)
                .foregroundColor(.orange)

            Text("No Match Found")
                .font(.headline)

            Text("We couldn't identify this pill. Consult your physician or pharmacist before taking any dose, and never take medication that is not prescribed to you.")
                .font(.subheadline)
                .foregroundColor(.secondary)
                .multilineTextAlignment(.center)
        }
        .padding()
        .background(Color(.secondarySystemBackground))
        .cornerRadius(12)
    }

    private var warningsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundColor(.yellow)
                Text("Warnings")
                    .font(.headline)
            }

            ForEach(result.warnings, id: \.self) { warning in
                Text("• \(warning)")
                    .font(.subheadline)
                    .foregroundColor(.secondary)
            }
        }
        .padding()
        .background(Color.yellow.opacity(0.1))
        .cornerRadius(12)
    }

    private var characteristicsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Detected Characteristics")
                .font(.headline)

            let chars = result.extractedCharacteristics

            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 12) {
                CharacteristicCard(icon: "paintpalette", label: "Color", value: chars.primaryColor.capitalized)
                CharacteristicCard(icon: "circle", label: "Shape", value: chars.shape.capitalized)
                CharacteristicCard(icon: "ruler", label: "Size", value: "\(chars.sizeMM) mm")
                CharacteristicCard(icon: "textformat.abc", label: "Imprint", value: chars.imprintFront ?? "None detected")
            }

            if chars.hasCoating {
                Label("Coated/film coating detected", systemImage: "drop.fill")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }

            if chars.hasSpecks {
                Label("Colored specks detected", systemImage: "sparkles")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
        }
        .padding()
        .background(Color(.secondarySystemBackground))
        .cornerRadius(12)
    }

    private var alternativeMatchesSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Other Possible Matches")
                .font(.headline)

            ForEach(result.alternativeMatches) { match in
                HStack {
                    VStack(alignment: .leading) {
                        Text(match.drugName)
                            .font(.subheadline.bold())
                        Text("\(match.strength) • \(match.manufacturer)")
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }

                    Spacer()

                    Text("\(Int(match.matchScore * 100))%")
                        .font(.caption)
                        .foregroundColor(.secondary)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(Color.gray.opacity(0.2))
                        .cornerRadius(4)
                }
                .padding(.vertical, 8)

                if match.id != result.alternativeMatches.last?.id {
                    Divider()
                }
            }
        }
        .padding()
        .background(Color(.secondarySystemBackground))
        .cornerRadius(12)
    }

    private var disclaimerSection: some View {
        VStack(spacing: 8) {
            Image(systemName: "info.circle")
                .foregroundColor(.blue)

            Text("Important Disclaimer")
                .font(.subheadline.bold())

            Text("This identification is for informational purposes only. Always verify medications with a pharmacist or healthcare provider before taking them. Do not rely solely on this app for medication identification.")
                .font(.caption)
                .foregroundColor(.secondary)
                .multilineTextAlignment(.center)
        }
        .padding()
        .background(Color.blue.opacity(0.1))
        .cornerRadius(12)
    }
}

// MARK: - Supporting Views

struct DetailRow: View {
    let label: String
    let value: String

    var body: some View {
        HStack {
            Text(label)
                .foregroundColor(.secondary)
            Spacer()
            Text(value)
                .fontWeight(.medium)
        }
        .font(.subheadline)
    }
}

struct CharacteristicCard: View {
    let icon: String
    let label: String
    let value: String

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: icon)
                .font(.title2)
                .foregroundColor(.blue)

            Text(label)
                .font(.caption)
                .foregroundColor(.secondary)

            Text(value)
                .font(.subheadline.bold())
        }
        .frame(maxWidth: .infinity)
        .padding()
        .background(Color(.tertiarySystemBackground))
        .cornerRadius(8)
    }
}

// MARK: - Manual Search View

struct ManualPillSearchView: View {
    @State private var selectedColor = "white"
    @State private var selectedShape = "round"
    @State private var imprint = ""
    @State private var size = ""

    let colors = ["white", "off-white", "yellow", "orange", "pink", "red", "purple", "blue", "green", "brown", "tan", "gray"]
    let shapes = ["round", "oval", "capsule", "oblong", "rectangle", "square", "triangle", "diamond"]

    var body: some View {
        Form {
            Section("Color") {
                Picker("Primary Color", selection: $selectedColor) {
                    ForEach(colors, id: \.self) { color in
                        Text(color.capitalized).tag(color)
                    }
                }
            }

            Section("Shape") {
                Picker("Shape", selection: $selectedShape) {
                    ForEach(shapes, id: \.self) { shape in
                        Text(shape.capitalized).tag(shape)
                    }
                }
            }

            Section("Imprint") {
                TextField("Numbers/letters on pill", text: $imprint)
                    .textInputAutocapitalization(.characters)
            }

            Section("Size (optional)") {
                TextField("Size in mm (e.g., 10)", text: $size)
                    .keyboardType(.decimalPad)
            }

            Section {
                Button("Search") {
                    // Trigger manual search
                }
                .frame(maxWidth: .infinity)
            }
        }
        .navigationTitle("Search by Description")
    }
}

// MARK: - Camera View

struct PillCameraView: UIViewControllerRepresentable {
    @Binding var capturedImage: UIImage?
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator {
        Coordinator(self)
    }

    class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let parent: PillCameraView

        init(_ parent: PillCameraView) {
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

// MARK: - API Extension

extension APIService {
    func identifyPill(image: UIImage) async throws -> PillIdentificationResult {
        guard let imageData = image.jpegData(compressionQuality: 0.8) else {
            throw APIError.invalidData
        }

        let base64Image = imageData.base64EncodedString()

        let endpoint = "/api/v1/pills/identify"
        let body: [String: Any] = ["image_base64": base64Image]

        // Call API and parse response
        let response: PillIdentificationAPIResponse = try await post(endpoint: endpoint, body: body)

        // Convert API response to app model
        return PillIdentificationResult(
            identified: response.identified,
            primaryMatch: response.primaryMatch.map { match in
                PillMatch(
                    ndcCode: match.ndcCode,
                    drugName: match.drugName,
                    genericName: match.genericName,
                    manufacturer: match.manufacturer,
                    strength: match.strength,
                    imprint: match.imprint,
                    color: match.color,
                    shape: match.shape,
                    sizeMM: match.sizeMM,
                    imageURL: match.imageURL.flatMap { URL(string: $0) },
                    deaSchedule: match.deaSchedule,
                    matchScore: match.matchScore
                )
            },
            alternativeMatches: response.alternativeMatches.map { match in
                PillMatch(
                    ndcCode: match.ndcCode,
                    drugName: match.drugName,
                    genericName: match.genericName,
                    manufacturer: match.manufacturer,
                    strength: match.strength,
                    imprint: match.imprint,
                    color: match.color,
                    shape: match.shape,
                    sizeMM: match.sizeMM,
                    imageURL: match.imageURL.flatMap { URL(string: $0) },
                    deaSchedule: match.deaSchedule,
                    matchScore: match.matchScore
                )
            },
            extractedCharacteristics: PillCharacteristics(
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
            warnings: response.warnings,
            confidence: response.confidence
        )
    }
}

// API Response types
struct PillIdentificationAPIResponse: Codable {
    let identified: Bool
    let primaryMatch: PillMatchResponse?
    let alternativeMatches: [PillMatchResponse]
    let characteristics: PillCharacteristicsResponse
    let warnings: [String]
    let confidence: Double

    enum CodingKeys: String, CodingKey {
        case identified
        case primaryMatch = "primary_match"
        case alternativeMatches = "alternative_matches"
        case characteristics = "extracted_characteristics"
        case warnings
        case confidence
    }
}

struct PillMatchResponse: Codable {
    let ndcCode: String
    let drugName: String
    let genericName: String
    let manufacturer: String
    let strength: String
    let imprint: String
    let color: String
    let shape: String
    let sizeMM: Double
    let imageURL: String?
    let deaSchedule: String?
    let matchScore: Double

    enum CodingKeys: String, CodingKey {
        case ndcCode = "ndc_code"
        case drugName = "drug_name"
        case genericName = "generic_name"
        case manufacturer
        case strength
        case imprint
        case color
        case shape
        case sizeMM = "size_mm"
        case imageURL = "image_url"
        case deaSchedule = "dea_schedule"
        case matchScore = "match_score"
    }
}

struct PillCharacteristicsResponse: Codable {
    let primaryColor: String
    let secondaryColor: String?
    let shape: String
    let sizeMM: Double
    let imprintFront: String?
    let imprintBack: String?
    let scoring: String
    let hasCoating: Bool
    let hasSpecks: Bool

    enum CodingKeys: String, CodingKey {
        case primaryColor = "primary_color"
        case secondaryColor = "secondary_color"
        case shape
        case sizeMM = "size_mm"
        case imprintFront = "imprint_front"
        case imprintBack = "imprint_back"
        case scoring
        case hasCoating = "coating"
        case hasSpecks = "specks"
    }
}

// MARK: - Preview

struct PillIdentifierView_Previews: PreviewProvider {
    static var previews: some View {
        PillIdentifierView()
    }
}
