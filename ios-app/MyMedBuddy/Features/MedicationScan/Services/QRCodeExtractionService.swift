import UIKit
import Vision

struct QRCodeExtractionService {
    func extractCodes(from image: UIImage, pageIndex: Int) async throws -> [ExtractedQRCodePayload] {
        guard let cgImage = image.cgImage else {
            throw QRCodeExtractionError.invalidImage
        }

        return try await withCheckedThrowingContinuation { continuation in
            let request = VNDetectBarcodesRequest { request, error in
                if let error {
                    continuation.resume(throwing: error)
                    return
                }

                let observations = request.results as? [VNBarcodeObservation] ?? []
                let payloads = observations.compactMap { observation -> ExtractedQRCodePayload? in
                    guard let value = observation.payloadStringValue, !value.isEmpty else { return nil }
                    let rect = observation.boundingBox
                    return ExtractedQRCodePayload(
                        pageIndex: pageIndex,
                        payload: value,
                        symbology: observation.symbology.rawValue,
                        boundingBox: [rect.minX, rect.minY, rect.width, rect.height]
                    )
                }
                continuation.resume(returning: payloads)
            }
            request.symbologies = [.qr, .ean13, .ean8, .code128, .code39, .dataMatrix, .upce]

            let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
            do {
                try handler.perform([request])
            } catch {
                continuation.resume(throwing: error)
            }
        }
    }
}

enum QRCodeExtractionError: LocalizedError {
    case invalidImage

    var errorDescription: String? {
        switch self {
        case .invalidImage:
            return "The scanned document page could not be analyzed for QR or barcode data."
        }
    }
}
