import SwiftUI

/// The pieces every grouped settings page is built from, so the iPhone settings
/// sheet, its pages and the problem-report sheet share one look. See
/// `docs/design/settings.md`, "Settings".

/// A grouped settings card: its rows stacked edge to edge on `groupedSurface`,
/// with the card radius.
public struct SettingsCard<Content: View>: View {
    private let content: Content

    public init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    public var body: some View {
        VStack(spacing: 0) {
            content
        }
        .background(
            MaxTheme.ColorToken.groupedSurface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }
}

/// The hairline between two rows of a settings card, inset from both edges.
public struct SettingsDivider: View {
    @Environment(\.displayScale) private var displayScale

    public init() {}

    public var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.groupedSeparator.color)
            .frame(height: 1 / displayScale)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .accessibilityHidden(true)
    }
}

/// A settings row's leading icon: 24 pt, no wider column, so the label starts
/// 52 pt from the card's edge.
public struct SettingsRowIcon: View {
    private let icon: MaxIcon

    public init(_ icon: MaxIcon) {
        self.icon = icon
    }

    public var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .accessibilityHidden(true)
    }
}

/// The trailing chevron of a settings row that pushes a page.
public struct SettingsChevron: View {
    public init() {}

    public var body: some View {
        MaxIcon.disclosure.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: 20, height: 20)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .accessibilityHidden(true)
    }
}

/// A caption under a settings card, inset to line up with the card's content.
public struct SettingsFooter: View {
    private let text: Text

    /// A footer whose words come from a catalog.
    public init(_ resource: LocalizedStringResource) {
        self.text = MaxTheme.text(resource, style: .caption)
    }

    /// A footer built from words already resolved, such as a count.
    public init(verbatim string: String) {
        self.text = MaxTheme.verbatim(string, style: .caption)
    }

    public var body: some View {
        text
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, 8)
    }
}

extension View {
    /// The frame of one settings row: at least the row height, with the screen
    /// margin on both sides.
    public func settingsRowFrame() -> some View {
        frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }
}

/// Every switch in the apps: the system switch on a softened
/// `statusGreen` track (`MaxStateGlass.switchTrackOpacity`, task 873) —
/// a translucent sage wash instead of the loud saturated fill, still dark
/// enough that the white knob reads in both appearances. The app's ink
/// tint would put a white knob on a near-white track in dark mode.
public struct MaxSwitchToggleStyle: ToggleStyle {
    public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        Toggle(configuration)
            .toggleStyle(.switch)
            .tint(
                MaxTheme.ColorToken.statusGreen.color
                    .opacity(MaxStateGlass.switchTrackOpacity)
            )
            .maxPointerCursor()
    }
}

extension ToggleStyle where Self == MaxSwitchToggleStyle {
    /// The soft sage-track switch every toggle uses. See `MaxSwitchToggleStyle`.
    public static var maxSwitch: MaxSwitchToggleStyle { MaxSwitchToggleStyle() }
}
