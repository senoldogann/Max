import SwiftUI

/// The shared empty, failure and offline states of `docs/design/states.md`,
/// "States": one look for every screen on both platforms, so a failed load
/// never shows up as a red paragraph with a plain-text retry.

/// The one action a state offers, such as "Try again" or "Pair again".
public struct MaxStateAction {
    public let title: LocalizedStringResource
    /// While true the label gives way to a spinner and the button is disabled,
    /// so a slow retry cannot be fired twice.
    public let isRunning: Bool
    public let perform: () -> Void

    public init(title: LocalizedStringResource, isRunning: Bool, perform: @escaping () -> Void) {
        self.title = title
        self.isRunning = isRunning
        self.perform = perform
    }
}

/// A full-area state: an icon in a muted circle, a short title, one or two
/// sentences, and at most one action. Centered, at most 320 pt wide, and
/// placed `topInset` below whatever sits above it.
public struct MaxStateView: View {
    private enum Message {
        case localized(LocalizedStringResource)
        case verbatim(String)
    }

    private let icon: MaxIcon
    private let title: LocalizedStringResource
    private let message: Message?
    private let action: MaxStateAction?
    @Environment(\.maxStateFill) private var fill

    /// An empty or informational state whose message comes from a catalog.
    public init(
        icon: MaxIcon, title: LocalizedStringResource, message: LocalizedStringResource,
        action: MaxStateAction?
    ) {
        self.icon = icon
        self.title = title
        self.message = .localized(message)
        self.action = action
    }

    /// A failed load: the title names what failed, the message is the
    /// owner-facing sentence from `ownerFacingErrorText(for:)`.
    public init(
        icon: MaxIcon, title: LocalizedStringResource, failure: String, action: MaxStateAction?
    ) {
        self.icon = icon
        self.title = title
        self.message = .verbatim(failure)
        self.action = action
    }

    public var body: some View {
        VStack(spacing: 0) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxStateMetrics.iconCircle, height: MaxStateMetrics.iconCircle)
                .background(fill.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(title, style: .rowTitle)
                .multilineTextAlignment(.center)
                .padding(.top, 16)
            messageText
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            if let action {
                MaxStateButton(action: action)
                    .padding(.top, 20)
            }
        }
        .frame(maxWidth: MaxStateMetrics.textWidth)
        .frame(maxWidth: .infinity)
        .padding(.top, MaxStateMetrics.topInset)
        .accessibilityElement(children: .contain)
    }

    @ViewBuilder
    private var messageText: some View {
        switch message {
        case .localized(let resource):
            MaxTheme.text(resource, style: .rowSubtitle)
        case .verbatim(let string):
            MaxTheme.verbatim(string, style: .rowSubtitle)
        case nil:
            EmptyView()
        }
    }
}

/// The small empty state for a narrow panel segment (the Mac
/// inspector's): a 40 pt icon circle and one line.
public struct MaxCompactStateView: View {
    private let icon: MaxIcon
    private let title: LocalizedStringResource
    @Environment(\.maxStateFill) private var fill

    public init(icon: MaxIcon, title: LocalizedStringResource) {
        self.icon = icon
        self.title = title
    }

    public var body: some View {
        HStack(spacing: 10) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: 40, height: 40)
                .background(fill.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(title, style: .rowSubtitle)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .contain)
    }
}

/// A failure that keeps the rows already on screen: one line under the
/// screen title with a small alert glyph, the owner-facing sentence, and a
/// "Try again" text button.
public struct MaxInlineError: View {
    private let message: String
    private let action: MaxStateAction
    @Environment(\.maxStateFill) private var fill

    public init(message: String, action: MaxStateAction) {
        self.message = message
        self.action = action
    }

    public var body: some View {
        HStack(alignment: .center, spacing: 10) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(message, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("inline-error-message")
            Button(action: action.perform) {
                ZStack {
                    MaxTheme.text(action.title, style: .namePill, color: .textPrimary)
                        .opacity(action.isRunning ? 0 : 1)
                    if action.isRunning {
                        ProgressView().controlSize(.small)
                    }
                }
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.maxPlain)
            .disabled(action.isRunning)
            .accessibilityIdentifier("inline-error-action")
        }
        .padding(.horizontal, 14)
        .background(
            fill.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
        // Contain, not combine: on the Mac a combined row becomes one button
        // labelled with the message, and "Try again" disappears.
        .accessibilityElement(children: .contain)
    }
}

/// The glass capsule every state action uses: 44 pt tall, the label in the
/// name-pill style, a spinner in place of the label while it runs.
struct MaxStateButton: View {
    let action: MaxStateAction
    @Environment(\.maxStateFill) private var fill

    var body: some View {
        Button(action: action.perform) {
            ZStack {
                MaxTheme.text(action.title, style: .namePill, color: .textPrimary)
                    .opacity(action.isRunning ? 0 : 1)
                if action.isRunning {
                    ProgressView().controlSize(.small)
                }
            }
            .padding(.horizontal, 20)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .maxGlassSurface(Capsule(), fill: fill)
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(action.isRunning)
        .accessibilityIdentifier("state-action")
    }
}

/// Dims a custom-drawn button while it is pressed, the way system buttons do.
public struct MaxPressedOpacityStyle: ButtonStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .opacity(configuration.isPressed ? 0.6 : 1)
            .maxPointerCursor()
    }
}

extension EnvironmentValues {
    /// The fill of a state's icon circle, inline error and action capsule:
    /// `surfaceMuted` on a screen's `background`, `groupedSurface` on a grouped
    /// settings page, where `surfaceMuted` would match the page in light mode.
    @Entry public var maxStateFill: MaxTheme.ColorToken = .surfaceMuted
}

/// The measures of the shared states, from `docs/design/states.md`, "States".
public enum MaxStateMetrics {
    public static let iconCircle: CGFloat = 56
    public static let textWidth: CGFloat = 320
    /// The gap between the screen title and a full-area state.
    public static let topInset: CGFloat = 48
}
