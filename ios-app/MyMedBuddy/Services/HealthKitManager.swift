/*
 HealthKitManager
 Minimal HealthKit authorization and sync status wrapper.
*/

import Foundation
import HealthKit

@MainActor
final class HealthKitManager: ObservableObject {
    @Published private(set) var isAvailable: Bool = HKHealthStore.isHealthDataAvailable()
    @Published private(set) var isAuthorized: Bool = false
    @Published private(set) var lastSyncDate: Date?
    @Published var lastError: String?

    private let healthStore = HKHealthStore()

    init() {
#if targetEnvironment(simulator)
        isAvailable = false
        isAuthorized = false
        lastError = nil
#else
        refreshAuthorizationStatus()
#endif
    }

    func requestAuthorization() async {
        guard isAvailable else {
            lastError = "Health data is not available on this device."
            isAuthorized = false
            return
        }

        guard let stepType = HKObjectType.quantityType(forIdentifier: .stepCount) else {
            lastError = "Unable to access HealthKit data types."
            isAuthorized = false
            return
        }

        do {
            let granted: Bool = try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Bool, Error>) in
                let shareTypes = Set<HKSampleType>()
                let readTypes: Set<HKObjectType> = [stepType]

                healthStore.requestAuthorization(toShare: shareTypes, read: readTypes) { success, error in
                    if let error {
                        continuation.resume(throwing: error)
                    } else {
                        continuation.resume(returning: success)
                    }
                }
            }

            isAuthorized = granted
            if granted {
                lastError = nil
            } else {
                lastError = "HealthKit permission was not granted."
            }
        } catch {
            isAuthorized = false
            lastError = error.localizedDescription
        }
    }

    func refreshAuthorizationStatus() {
#if targetEnvironment(simulator)
        isAuthorized = false
#else
        guard isAvailable, let stepType = HKObjectType.quantityType(forIdentifier: .stepCount) else {
            isAuthorized = false
            return
        }

        let status = healthStore.authorizationStatus(for: stepType)
        isAuthorized = status == .sharingAuthorized
#endif
    }

    func syncMedicationLogs(_ entries: [MedicationLogEntry]) {
        guard isAuthorized else {
            lastError = "HealthKit is not authorized."
            return
        }

        // Placeholder sync marker for development builds until full HealthKit write model is finalized.
        lastSyncDate = Date()
        lastError = nil
        _ = entries
    }
}
