import SwiftUI

/// The persistent Never ask indicator inside the composer (task 830,
/// docs/never-ask.md): a `statusGreen` dot and the mode's name on a
/// soft green capsule, the mockup's pill. It is the one always-visible
/// sign that approval cards are off, so it reads as a state, never a
/// control: no tap, and VoiceOver hears the name once, through the
/// identifier the UI tests assert on. The composer shows it only
/// while the policy says the mode is on (`neverAskPillVisible`).
struct NeverAskPill: View {
    @Environment(\.locale) private var locale

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(MaxTheme.ColorToken.statusGreen.color)
                .frame(width: 7, height: 7)
            MaxTheme.verbatim(
                neverAskTitle(locale: locale), style: .caption, color: .statusGreen
            )
            .lineLimit(1)
            .fixedSize()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(
            MaxTheme.ColorToken.statusGreen.color.opacity(0.12), in: Capsule()
        )
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: neverAskTitle(locale: locale)))
        .accessibilityIdentifier("composer-never-ask-pill")
    }
}
