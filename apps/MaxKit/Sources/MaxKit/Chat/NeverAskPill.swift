import SwiftUI

/// The Never ask indicator (tasks 830, 933): a green dot beside the
/// field, a state never a control. The owner asked for the words to go
/// (2026-12-17), so the name lives only in VoiceOver and, on the Mac,
/// in the pointer's help tag. Checking keeps the green (the mode may be
/// on) under its own identifier.
struct NeverAskPill: View {
    let indicator: NeverAskIndicator

    @Environment(\.locale) private var locale

    private var title: String {
        indicator == .checking
            ? neverAskCheckingTitle(locale: locale) : neverAskTitle(locale: locale)
    }

    var body: some View {
        Circle()
            .fill(MaxTheme.ColorToken.statusGreen.color)
            .frame(width: 8, height: 8)
            .frame(width: 20, height: 20)
            .contentShape(Rectangle())
            #if os(macOS)
                .help(Text(verbatim: title))
            #endif
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(verbatim: title))
            .accessibilityIdentifier(
                indicator == .checking ? "composer-never-ask-checking" : "composer-never-ask-pill"
            )
    }
}
