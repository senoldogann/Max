import SwiftUI

/// The Mac hand follows the enabled hit area, never a global cursor stack.
extension View {
    public func maxPointerCursor(when actionable: Bool = true) -> some View {
        #if os(macOS)
            modifier(MaxPointerCursor(actionable: actionable))
        #else
            self
        #endif
    }
}

#if os(macOS)
    private struct MaxPointerCursor: ViewModifier {
        let actionable: Bool
        @Environment(\.isEnabled) private var isEnabled

        func body(content: Content) -> some View {
            content.pointerStyle(isEnabled && actionable ? .link : nil)
        }
    }
#endif

/// Keep the system's plain button behavior, including menu activation.
public struct MaxPlainButtonStyle: PrimitiveButtonStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        Button(configuration).buttonStyle(.plain).maxPointerCursor()
    }
}

extension PrimitiveButtonStyle where Self == MaxPlainButtonStyle {
    public static var maxPlain: Self { MaxPlainButtonStyle() }
}

/// Icon-only chrome uses ink, never a background plate (task 794).
public enum MaxIconButtonStyle: ButtonStyle {
    case chrome, quiet, selected, picture

    public func makeBody(configuration: Configuration) -> some View {
        MaxIconButtonBody(style: self, configuration: configuration)
    }

    func ink(accent: MaxTheme.ColorPair, highlighted: Bool) -> MaxTheme.ColorPair {
        switch self {
        case .chrome: return highlighted ? MaxTheme.ColorToken.textSecondary.pair : MaxTheme.ColorToken.textPrimary.pair
        case .quiet: return highlighted ? MaxTheme.ColorToken.textPrimary.pair : MaxTheme.ColorToken.textSecondary.pair
        case .selected: return accent
        case .picture: return MaxTheme.ColorToken.cardText.pair
        }
    }
}

private struct MaxIconButtonBody: View {
    let style: MaxIconButtonStyle
    let configuration: ButtonStyleConfiguration
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.isFocused) private var focused
    @State private var hovered = false

    var body: some View {
        let highlighted = isEnabled && (hovered || focused)
        configuration.label
            .foregroundStyle(Color(pair: style.ink(accent: appearance.tokens.accent, highlighted: highlighted)))
            .shadow(color: style == .picture ? .black : .clear, radius: 1)
            #if os(iOS)
                .frame(minWidth: MaxTheme.Spacing.minTouchTarget, minHeight: MaxTheme.Spacing.minTouchTarget)
            #endif
            .contentShape(Rectangle())
            .opacity(opacity)
            .onHover { hovered = $0 }
            .maxPointerCursor()
    }

    private var opacity: Double {
        if !isEnabled { return 0.4 }
        if configuration.isPressed { return 0.55 }
        return style != .chrome && hovered ? 0.8 : 1
    }
}
