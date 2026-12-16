import MaxKit
import SwiftUI

/// The Mac's two capsule buttons for row actions such as Allow / Deny and
/// Accept / Hide: 28 pt tall, the Mac control size, never the 44 pt iPhone
/// capsule. The primary one takes the chat theme's accent with its own
/// on-accent label, so the label stays readable in every theme and mode
/// (`.borderedProminent` paints a white label on the light ink accent of
/// dark mode).

/// The one main action of a row: the accent capsule.
struct MacPrimaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        MacPrimaryButtonBody(configuration: configuration)
    }
}

/// The other actions of a row: a `surfaceMuted` capsule with a
/// `textPrimary` label.
struct MacSecondaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        MacCapsuleLabel(
            label: configuration.label,
            fill: MaxTheme.ColorToken.surfaceMuted.color,
            foreground: MaxTheme.ColorToken.textPrimary.color,
            isPressed: configuration.isPressed
        )
    }
}

/// Reads the appearance from the environment, which a `ButtonStyle` cannot.
private struct MacPrimaryButtonBody: View {
    let configuration: ButtonStyleConfiguration
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        MacCapsuleLabel(
            label: configuration.label,
            fill: Color(pair: appearance.tokens.accent),
            foreground: Color(pair: appearance.tokens.onAccent),
            isPressed: configuration.isPressed
        )
    }
}

private struct MacCapsuleLabel<Label: View>: View {
    let label: Label
    let fill: Color
    let foreground: Color
    let isPressed: Bool
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        label
            .font(MaxTheme.TextStyle.body.font.weight(.medium))
            .foregroundStyle(foreground)
            .lineLimit(1)
            .padding(.horizontal, 14)
            .frame(height: 28)
            .background(fill, in: Capsule())
            .contentShape(Capsule())
            .opacity(isEnabled ? (isPressed ? 0.7 : 1) : 0.5)
            .maxPointerCursor()
    }
}
