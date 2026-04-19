import SwiftUI

struct PanelCard<Content: View>: View {
    @Environment(\.appTheme) private var theme

    let altStyle: Bool
    let content: Content

    init(
        altStyle: Bool = false,
        @ViewBuilder content: () -> Content
    ) {
        self.altStyle = altStyle
        self.content = content()
    }

    var body: some View {
        content
            .padding(theme.spacing.lg)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(backgroundShape)
            .overlay(
                RoundedRectangle(cornerRadius: 16)
                    .stroke(theme.colors.strokeHairline, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 16))
    }

    @ViewBuilder
    private var backgroundShape: some View {
        if theme.isDark {
            RoundedRectangle(cornerRadius: 16)
                .fill(.ultraThinMaterial)
                .overlay(
                    RoundedRectangle(cornerRadius: 16)
                        .fill(altStyle ? theme.colors.panelAlt : theme.colors.panel)
                )
        } else {
            RoundedRectangle(cornerRadius: 16)
                .fill(altStyle ? theme.colors.panelAlt : theme.colors.panel)
        }
    }
}

struct StatusBadge: View {
    @Environment(\.appTheme) private var theme

    let level: SafetyLevel

    var body: some View {
        HStack(spacing: theme.spacing.xs) {
            Image(systemName: level.icon)
            Text(level.label)
        }
        .font(theme.typography.caption.weight(.semibold))
        .foregroundStyle(level.color)
        .padding(.horizontal, theme.spacing.sm)
        .padding(.vertical, theme.spacing.xs)
        .background(level.color.opacity(theme.isDark ? 0.24 : 0.14))
        .clipShape(Capsule())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(level.label) status")
    }
}

struct StatusCard<ActionContent: View>: View {
    @Environment(\.appTheme) private var theme

    let title: String
    let level: SafetyLevel
    let message: String
    let actions: ActionContent?

    init(
        title: String,
        level: SafetyLevel,
        message: String,
        @ViewBuilder actions: () -> ActionContent
    ) {
        self.title = title
        self.level = level
        self.message = message
        self.actions = actions()
    }

    init(
        title: String,
        level: SafetyLevel,
        message: String
    ) where ActionContent == EmptyView {
        self.title = title
        self.level = level
        self.message = message
        self.actions = nil
    }

    var body: some View {
        PanelCard {
            VStack(alignment: .leading, spacing: theme.spacing.sm) {
                HStack(alignment: .firstTextBaseline, spacing: theme.spacing.sm) {
                    Text(title)
                        .font(theme.typography.headline)
                        .foregroundStyle(theme.colors.textPrimary)
                    Spacer()
                    StatusBadge(level: level)
                }

                Text(message)
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textSecondary)

                if let actions {
                    actions
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("\(title). \(level.label). \(message)")
    }
}

struct PrimaryButton: View {
    @Environment(\.appTheme) private var theme

    let title: String
    let icon: String?
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: theme.spacing.sm) {
                if let icon {
                    Image(systemName: icon)
                }
                Text(title)
            }
            .font(theme.typography.bodyStrong)
            .frame(maxWidth: .infinity)
            .frame(minHeight: 52)
            .foregroundStyle(.white)
            .background(theme.colors.accentPrimary)
            .clipShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
    }
}

struct SecondaryButton: View {
    @Environment(\.appTheme) private var theme

    let title: String
    let icon: String?
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: theme.spacing.sm) {
                if let icon {
                    Image(systemName: icon)
                }
                Text(title)
            }
            .font(theme.typography.bodyStrong)
            .frame(maxWidth: .infinity)
            .frame(minHeight: 52)
            .foregroundStyle(theme.colors.textPrimary)
            .background(theme.colors.panelAlt)
            .overlay(
                RoundedRectangle(cornerRadius: 12)
                    .stroke(theme.colors.strokeHairline, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
    }
}

struct InfoRow: View {
    @Environment(\.appTheme) private var theme

    let icon: String
    let title: String
    let value: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: theme.spacing.md) {
                Image(systemName: icon)
                    .foregroundStyle(theme.colors.accentPrimary)
                    .frame(width: 24)
                Text(title)
                    .font(theme.typography.body)
                    .foregroundStyle(theme.colors.textPrimary)
                Spacer()
                Text(value)
                    .font(theme.typography.supporting)
                    .foregroundStyle(theme.colors.textSecondary)
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(theme.colors.textMuted)
            }
            .padding(.horizontal, theme.spacing.lg)
            .frame(minHeight: 52)
            .background(theme.colors.panel)
            .overlay(
                RoundedRectangle(cornerRadius: 12)
                    .stroke(theme.colors.strokeHairline, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
    }
}

struct SafetyStripModel {
    let majorIssues: Int
    let cautionIssues: Int
    let nextDoseDue: String
    let overdueReminders: Int
}

struct SafetyStrip: View {
    @Environment(\.appTheme) private var theme

    let model: SafetyStripModel
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            PanelCard(altStyle: true) {
                VStack(alignment: .leading, spacing: theme.spacing.md) {
                    HStack {
                        Text("Safety Overview")
                            .font(theme.typography.headline)
                            .foregroundStyle(theme.colors.textPrimary)
                        Spacer()
                        Image(systemName: "chevron.right")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(theme.colors.textMuted)
                    }

                    HStack(spacing: theme.spacing.md) {
                        metricView(
                            icon: SafetyLevel.major.icon,
                            label: "Major",
                            value: "\(model.majorIssues)",
                            valueColor: SafetyLevel.major.color
                        )
                        metricView(
                            icon: SafetyLevel.caution.icon,
                            label: "Caution",
                            value: "\(model.cautionIssues)",
                            valueColor: SafetyLevel.caution.color
                        )
                        metricView(
                            icon: "clock.fill",
                            label: "Next Dose",
                            value: model.nextDoseDue,
                            valueColor: theme.colors.textPrimary
                        )
                        metricView(
                            icon: "bell.badge.fill",
                            label: "Overdue",
                            value: "\(model.overdueReminders)",
                            valueColor: model.overdueReminders > 0 ? SafetyLevel.major.color : theme.colors.textPrimary
                        )
                    }
                }
            }
        }
        .buttonStyle(.plain)
    }

    private func metricView(
        icon: String,
        label: String,
        value: String,
        valueColor: Color
    ) -> some View {
        VStack(alignment: .leading, spacing: theme.spacing.xs) {
            HStack(spacing: theme.spacing.xs) {
                Image(systemName: icon)
                Text(label)
            }
            .font(theme.typography.caption)
            .foregroundStyle(theme.colors.textSecondary)

            Text(value)
                .font(theme.typography.bodyStrong)
                .foregroundStyle(valueColor)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
