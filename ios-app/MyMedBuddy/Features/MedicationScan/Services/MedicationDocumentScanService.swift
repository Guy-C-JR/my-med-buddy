import Foundation
import UIKit

struct MedicationDocumentScanService {
    private let enhancer = DocumentImageEnhancer()
    private let ocrService = OCRService()
    private let qrService = QRCodeExtractionService()
    private let apiService: APIService

    init(apiService: APIService = .shared) {
        self.apiService = apiService
    }

    func preparePages(
        _ images: [UIImage],
        progress: @escaping @Sendable (MedicationDocumentProcessingStep) async -> Void
    ) async throws -> ([MedicationScanPageInput], [ExtractedQRCodePayload], String) {
        var qrCodes: [ExtractedQRCodePayload] = []

        await progress(.enhancing)
        let enhancedImages = images.map { enhancer.enhance($0) }

        await progress(.detectingCodes)
        for (index, image) in enhancedImages.enumerated() {
            let extracted = try await qrService.extractCodes(from: image, pageIndex: index)
            qrCodes.append(contentsOf: extracted)
        }

        let resolvedBarcodes: MedicationBarcodeResolutionResponseContract
        do {
            resolvedBarcodes = try await apiService.resolveMedicationBarcodes(codes: qrCodes)
        } catch {
            resolvedBarcodes = MedicationBarcodeResolutionResponseContract(
                resolvedCodes: [],
                matchedNDCs: [],
                barcodeHintText: ""
            )
        }
        let barcodeHintsByPage = Self.barcodeHintsByPage(from: resolvedBarcodes.resolvedCodes)

        var preparedPages: [MedicationScanPageInput] = []
        await progress(.readingText)
        for (index, image) in enhancedImages.enumerated() {
            let recognizedText = try await ocrService.recognizeText(in: image)
            let barcodeHintText = barcodeHintsByPage[index]
            let mergedText = [barcodeHintText, recognizedText]
                .compactMap { value in
                    guard let value, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
                    return value
                }
                .joined(separator: "\n")

            preparedPages.append(
                MedicationScanPageInput(
                    pageIndex: index,
                    image: images[index],
                    enhancedImage: image,
                    ocrText: mergedText,
                    width: Int(image.size.width),
                    height: Int(image.size.height)
                )
            )
        }

        let sourceText = preparedPages.map(\.ocrText).joined(separator: "\n\n")
        return (preparedPages, qrCodes, sourceText)
    }

    func sendForParsing(
        userID: String?,
        pages: [MedicationScanPageInput],
        qrCodes: [ExtractedQRCodePayload],
        currentMedications: [MedicationDocumentProfileMedication],
        sourceText: String,
        progress: @escaping @Sendable (MedicationDocumentProcessingStep) async -> Void
    ) async throws -> MedicationDocumentScanResponseContract {
        await progress(.extractingMeds)
        let requestPages = pages.map {
            MedicationDocumentRequestPage(
                pageIndex: $0.pageIndex,
                imageBase64: $0.imageBase64,
                ocrText: $0.ocrText,
                width: $0.width,
                height: $0.height
            )
        }

        let response = try await apiService.scanMedicationDocument(
            userID: userID,
            pages: requestPages,
            qrCodes: qrCodes,
            currentMedications: currentMedications,
            sourceTextRaw: sourceText
        )
        await progress(.validating)
        return response
    }

    private static func barcodeHintsByPage(
        from resolvedCodes: [ResolvedMedicationBarcodeContract]
    ) -> [Int: String] {
        var grouped: [Int: [String]] = [:]
        for code in resolvedCodes {
            guard let hint = code.hintText, !hint.isEmpty else { continue }
            grouped[code.pageIndex, default: []].append(hint)
        }
        return grouped.mapValues { hints in
            Array(NSOrderedSet(array: hints)) // preserve first-seen order, drop duplicates
                .compactMap { $0 as? String }
                .joined(separator: "\n")
        }
    }
}
