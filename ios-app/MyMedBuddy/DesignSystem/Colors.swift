import SwiftUI

enum AppearanceMode: String, CaseIterable, Identifiable {
    case system
    case light
    case dark

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .system: return "System"
        case .light: return "Light"
        case .dark: return "Dark"
        }
    }

    var colorSchemeOverride: ColorScheme? {
        switch self {
        case .system: return nil
        case .light: return .light
        case .dark: return .dark
        }
    }
}

struct AppColors {
    let bgPrimary: Color
    let bgSecondary: Color
    let panel: Color
    let panelAlt: Color
    let strokeHairline: Color
    let divider: Color

    let textPrimary: Color
    let textSecondary: Color
    let textMuted: Color

    let accentPrimary: Color
    let accentSecondary: Color
}

struct AppTheme {
    let colors: AppColors
    let typography: AppTypography
    let spacing: AppSpacing
    let isDark: Bool

    static func resolve(mode: AppearanceMode, systemScheme: ColorScheme) -> AppTheme {
        let resolvedIsDark: Bool
        switch mode {
        case .system:
            resolvedIsDark = systemScheme == .dark
        case .light:
            resolvedIsDark = false
        case .dark:
            resolvedIsDark = true
        }

        return resolvedIsDark ? darkClinical : lightClinical
    }

    static let lightClinical = AppTheme(
        colors: AppColors(
            bgPrimary: Color(hex: 0xF6F8FB),
            bgSecondary: .white,
            panel: .white,
            panelAlt: Color(hex: 0xF0F4F9),
            strokeHairline: Color(red: 20.0 / 255.0, green: 40.0 / 255.0, blue: 70.0 / 255.0, opacity: 0.10),
            divider: Color(red: 20.0 / 255.0, green: 40.0 / 255.0, blue: 70.0 / 255.0, opacity: 0.08),
            textPrimary: Color(hex: 0x0B1220),
            textSecondary: Color(red: 11.0 / 255.0, green: 18.0 / 255.0, blue: 32.0 / 255.0, opacity: 0.72),
            textMuted: Color(red: 11.0 / 255.0, green: 18.0 / 255.0, blue: 32.0 / 255.0, opacity: 0.55),
            accentPrimary: Color(hex: 0x0B5FFF),
            accentSecondary: Color(hex: 0x0AA6A6)
        ),
        typography: .default,
        spacing: .default,
        isDark: false
    )

    static let darkClinical = AppTheme(
        colors: AppColors(
            bgPrimary: Color(hex: 0x0B0E14),
            bgSecondary: Color(hex: 0x0F1420),
            panel: Color(red: 28.0 / 255.0, green: 34.0 / 255.0, blue: 48.0 / 255.0, opacity: 0.88),
            panelAlt: Color(red: 24.0 / 255.0, green: 30.0 / 255.0, blue: 42.0 / 255.0, opacity: 0.85),
            strokeHairline: Color(red: 160.0 / 255.0, green: 190.0 / 255.0, blue: 230.0 / 255.0, opacity: 0.18),
            divider: Color(red: 160.0 / 255.0, green: 190.0 / 255.0, blue: 230.0 / 255.0, opacity: 0.12),
            textPrimary: Color(red: 235.0 / 255.0, green: 240.0 / 255.0, blue: 250.0 / 255.0),
            textSecondary: Color(red: 190.0 / 255.0, green: 205.0 / 255.0, blue: 228.0 / 255.0, opacity: 0.90),
            textMuted: Color(red: 190.0 / 255.0, green: 205.0 / 255.0, blue: 228.0 / 255.0, opacity: 0.65),
            accentPrimary: Color(hex: 0x40DCFF),
            accentSecondary: Color(hex: 0x28D6B4)
        ),
        typography: .default,
        spacing: .default,
        isDark: true
    )
}

enum SafetyLevel: String, CaseIterable, Identifiable {
    case ok
    case info
    case caution
    case major

    var id: String { rawValue }

    var color: Color {
        switch self {
        case .ok: return Color(hex: 0x1F9D5A)
        case .info: return Color(hex: 0x1976D2)
        case .caution: return Color(hex: 0xB26A00)
        case .major: return Color(hex: 0xC62828)
        }
    }

    var icon: String {
        switch self {
        case .ok: return "checkmark.seal.fill"
        case .info: return "info.circle.fill"
        case .caution: return "exclamationmark.triangle.fill"
        case .major: return "xmark.octagon.fill"
        }
    }

    var label: String {
        switch self {
        case .ok: return "OK"
        case .info: return "INFO"
        case .caution: return "CAUTION"
        case .major: return "MAJOR"
        }
    }

    var defaultMessage: String {
        switch self {
        case .ok: return "No known interaction issues based on current list."
        case .info: return "Guidance available to improve medication safety coverage."
        case .caution: return "Action recommended to reduce risk."
        case .major: return "Avoid combining and contact clinician or pharmacist."
        }
    }
}

private struct AppThemeEnvironmentKey: EnvironmentKey {
    static let defaultValue = AppTheme.lightClinical
}

extension EnvironmentValues {
    var appTheme: AppTheme {
        get { self[AppThemeEnvironmentKey.self] }
        set { self[AppThemeEnvironmentKey.self] = newValue }
    }
}

extension Color {
    init(hex: UInt64, alpha: Double = 1.0) {
        let red = Double((hex >> 16) & 0xFF) / 255.0
        let green = Double((hex >> 8) & 0xFF) / 255.0
        let blue = Double(hex & 0xFF) / 255.0
        self.init(red: red, green: green, blue: blue, opacity: alpha)
    }
}
