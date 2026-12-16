import SwiftUI

/// The two capsule buttons of `docs/design.md`: prominent glass tinted
/// with the accent for the one main action of a screen or sheet, and
/// plain glass for everything beside it.
/// Both are at least 44 pt tall, with the label in the `namePill` style; they
/// dim while pressed and while disabled. A caller that wants equal-width
/// buttons gives each label `.frame(maxWidth: .infinity)`.

/// The main action: the chat theme's accent with its glyph color, so it
/// follows the owner's appearance setting and stays the screen's one accent.
public struct MaxPrimaryCapsuleStyle: ButtonStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        MaxPrimaryCapsule(configuration: configuration)
    }
}

/// Every other action: `textPrimary` on plain glass.
public struct MaxSecondaryCapsuleStyle: ButtonStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        MaxCapsule(
            label: configuration.label,
            ink: MaxTheme.ColorToken.textPrimary.color,
            tint: nil,
            isPressed: configuration.isPressed
        )
    }
}

private struct MaxPrimaryCapsule: View {
    let configuration: ButtonStyleConfiguration
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        MaxCapsule(
            label: configuration.label,
            ink: Color(pair: appearance.tokens.onAccent),
            tint: Color(pair: appearance.tokens.accent),
            isPressed: configuration.isPressed
        )
    }
}

private struct MaxCapsule: View {
    let label: ButtonStyleConfiguration.Label
    let ink: Color
    /// The accent of the one main action; nil for plain glass beside it.
    let tint: Color?
    let isPressed: Bool
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        label
            .font(MaxTheme.TextStyle.namePill.font)
            .foregroundStyle(ink)
            .tint(ink)
            .padding(.horizontal, 20)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .modifier(MaxCapsuleGlass(tint: tint))
            .contentShape(Capsule())
            .opacity(isPressed || !isEnabled ? 0.6 : 1)
            .maxPointerCursor()
    }
}

/// The capsule's glass: prominent and tinted for the one main action,
/// plain beside it, both from the shared floating-control dress.
private struct MaxCapsuleGlass: ViewModifier {
    let tint: Color?

    func body(content: Content) -> some View {
        if let tint {
            content.maxProminentGlassSurface(Capsule(), tint: tint)
        } else {
            content.maxGlassSurface(Capsule(), fill: .surfaceMuted)
        }
    }
}
