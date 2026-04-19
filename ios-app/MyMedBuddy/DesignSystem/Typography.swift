import SwiftUI

struct AppTypography {
    let largeTitle: Font
    let title: Font
    let headline: Font
    let body: Font
    let bodyStrong: Font
    let supporting: Font
    let caption: Font
    let monoTime: Font

    static let `default` = AppTypography(
        largeTitle: .system(size: 30, weight: .bold, design: .rounded),
        title: .title2.weight(.semibold),
        headline: .headline,
        body: .system(size: 17, weight: .regular, design: .default),
        bodyStrong: .system(size: 17, weight: .semibold, design: .default),
        supporting: .system(size: 15, weight: .regular, design: .default),
        caption: .system(size: 14, weight: .regular, design: .default),
        monoTime: .system(size: 17, weight: .medium, design: .monospaced)
    )
}
