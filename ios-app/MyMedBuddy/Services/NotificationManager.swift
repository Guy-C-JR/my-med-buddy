/*
 NotificationManager
 Local notification permission and medication reminder scheduling.
*/

import Foundation
import UserNotifications

@MainActor
final class NotificationManager: ObservableObject {
    @Published private(set) var isAuthorized = false
    @Published var lastError: String?

    private let notificationCenter = UNUserNotificationCenter.current()

    init() {
        refreshAuthorizationStatus()
    }

    func requestAuthorization() async {
        do {
            let granted: Bool = try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Bool, Error>) in
                notificationCenter.requestAuthorization(options: [.alert, .sound, .badge]) { granted, error in
                    if let error {
                        continuation.resume(throwing: error)
                    } else {
                        continuation.resume(returning: granted)
                    }
                }
            }
            isAuthorized = granted
            lastError = granted ? nil : "Notification permission was not granted."
        } catch {
            isAuthorized = false
            lastError = error.localizedDescription
        }
    }

    func refreshAuthorizationStatus() {
        notificationCenter.getNotificationSettings { [weak self] settings in
            Task { @MainActor in
                guard let self else { return }
                self.isAuthorized = settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional
            }
        }
    }

    func scheduleMedicationReminder(for reminder: MedicationReminder, medicationName: String) async -> String? {
        if !isAuthorized {
            await requestAuthorization()
        }

        guard isAuthorized else { return nil }

        let identifier = reminder.notificationId ?? "med-reminder-\(reminder.id.uuidString)"
        let content = UNMutableNotificationContent()
        content.title = "Medication Reminder"
        content.body = "Time to take \(medicationName)."
        content.sound = .default

        let trigger = makeTrigger(for: reminder)
        let request = UNNotificationRequest(identifier: identifier, content: content, trigger: trigger)

        do {
            try await addRequest(request)
            return identifier
        } catch {
            lastError = error.localizedDescription
            return nil
        }
    }

    func cancelReminder(identifier: String) {
        notificationCenter.removePendingNotificationRequests(withIdentifiers: [identifier])
    }

    func cancelReminders(identifiers: [String]) {
        notificationCenter.removePendingNotificationRequests(withIdentifiers: identifiers)
    }

    private func makeTrigger(for reminder: MedicationReminder) -> UNNotificationTrigger {
        let calendar = Calendar.current

        switch reminder.repeatInterval {
        case .none:
            let nextDate = nextDateForOneTimeReminder(reminder.time)
            let components = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: nextDate)
            return UNCalendarNotificationTrigger(dateMatching: components, repeats: false)

        case .every4Hours, .every6Hours, .every8Hours, .every12Hours:
            let seconds = intervalSeconds(for: reminder.repeatInterval)
            return UNTimeIntervalNotificationTrigger(timeInterval: seconds, repeats: true)

        case .weekly:
            var components = calendar.dateComponents([.hour, .minute], from: reminder.time)
            components.weekday = calendar.component(.weekday, from: reminder.time)
            return UNCalendarNotificationTrigger(dateMatching: components, repeats: true)

        case .daily, .weekdays, .weekends, .custom:
            // Weekday/weekend/custom recurrence handling can be expanded with multiple requests.
            let components = calendar.dateComponents([.hour, .minute], from: reminder.time)
            return UNCalendarNotificationTrigger(dateMatching: components, repeats: true)
        }
    }

    private func nextDateForOneTimeReminder(_ source: Date) -> Date {
        let calendar = Calendar.current
        let now = Date()
        let timeParts = calendar.dateComponents([.hour, .minute], from: source)
        let today = calendar.date(bySettingHour: timeParts.hour ?? 8, minute: timeParts.minute ?? 0, second: 0, of: now) ?? now
        if today > now {
            return today
        }
        return calendar.date(byAdding: .day, value: 1, to: today) ?? today
    }

    private func intervalSeconds(for interval: MedicationReminder.RepeatInterval) -> TimeInterval {
        switch interval {
        case .every4Hours:
            return 4 * 60 * 60
        case .every6Hours:
            return 6 * 60 * 60
        case .every8Hours:
            return 8 * 60 * 60
        case .every12Hours:
            return 12 * 60 * 60
        default:
            return 24 * 60 * 60
        }
    }

    private func addRequest(_ request: UNNotificationRequest) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            notificationCenter.add(request) { error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume(returning: ())
                }
            }
        }
    }
}
