import MaxKit
import SwiftUI

/// The connection state the rail avatar's dot and the status pill carry.
enum MacConnectionState {
    case connected
    case reconnecting
    case notRunning

    var dotToken: MaxTheme.ColorToken {
        switch self {
        case .connected: return .statusGreen
        case .reconnecting: return .statusAmber
        case .notRunning: return .destructive
        }
    }
}

/// The icon rail of `docs/mac-design.md`: the avatar where no large
/// mascot shows, the destinations vertically centered with Search
/// and New chat, and Settings and the menu at the foot. It replaces the
/// sidebar; the destinations switch the column beside it. Every rail
/// icon sits on its own glass circle in one container, the selected one
/// tinted, so the rail reads as the floating control layer it is.
///
/// Search opens the command palette (step 8 of the redesign), over
/// whichever destination shows; `⌘K` is its shortcut.
struct MacRail: View {
    let selection: Destination?
    let session: ChatSession?
    let connectionState: MacConnectionState
    let pendingApprovals: Int
    /// How many things wait on the owner: the Needs you entry's badge, absent at zero.
    let needsYouCount: Int
    /// Whether the avatar carries the connection dot and approvals
    /// badge: only on the pages where the status pill is not visible,
    /// so the state shows in one place at a time (decision 3317). In
    /// chat the pill carries it, and the inspector header while the
    /// inspector is open.
    let showsAvatarStatus: Bool
    /// Whether the rail shows its mascot: only where no large one
    /// does, so it never shows twice (task 795). Where it stands
    /// down, its space and ⌘I stay; the toggle pill is the visible way.
    let showsMascot: Bool
    let isInspectorShown: Bool
    let canStartNewChat: Bool
    let onSelect: (Destination) -> Void
    let onSearch: () -> Void
    let onNewChat: () -> Void
    let onAvatar: () -> Void
    /// Opens the Needs you list sheet.
    let onNeedsYou: () -> Void
    /// Stops every run in flight, after the root's confirmation; nil while
    /// maxd is unreachable, which disables the menu item.
    let onStopEverything: (() -> Void)?
    /// Opens the settings card over the window (`⌘,` is the app menu's).
    let onSettings: () -> Void

    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    @State private var menuHovered = false

    var body: some View {
        MaxGlassContainer(spacing: 4) {
            VStack(spacing: 4) {
                if showsMascot {
                    MacRailAvatar(
                        session: session,
                        connectionState: connectionState,
                        pendingApprovals: pendingApprovals,
                        showsStatus: showsAvatarStatus,
                        isInspectorShown: isInspectorShown,
                        action: onAvatar
                    )
                    .padding(.bottom, 12)
                } else {
                    // The mascot's space, so destinations do not move,
                    // with ⌘I on a hidden button as the avatar carried it.
                    Color.clear
                        .frame(width: avatarSize, height: avatarSize)
                        .padding(.bottom, 12)
                        .background {
                            Button("", action: onAvatar)
                                .keyboardShortcut("i", modifiers: .command)
                                .frame(width: 0, height: 0)
                                .opacity(0)
                                .allowsHitTesting(false)
                                .accessibilityHidden(true)
                        }
                }
                needsYouButton
                    .padding(.bottom, 8)
                Spacer(minLength: 0)
                ForEach(Destination.allCases) { destination in
                    if destination == .feed {
                        railButton(
                            icon: .search, title: String(localized: "Search"), identifier: "rail-search",
                            isSelected: false, shortcut: "k", action: onSearch
                        )
                    }
                    railButton(
                        icon: destination.icon, title: destination.title,
                        identifier: "rail-\(destination.rawValue)",
                        isSelected: destination == selection,
                        shortcut: destination.shortcut
                    ) {
                        onSelect(destination)
                    }
                }
                Divider()
                    .frame(width: 32)
                    .padding(.vertical, 8)
                railButton(
                    icon: .squarePlus, title: String(localized: "New chat"), identifier: "rail-new-chat",
                    isSelected: false, shortcut: nil, action: onNewChat
                )
                .disabled(!canStartNewChat)
                Spacer(minLength: 0)
                railButton(
                    icon: .settings, title: String(localized: "Settings"), identifier: "rail-settings",
                    isSelected: false, shortcut: nil, action: onSettings
                )
                menuButton
            }
        }
        .padding(.top, 40)
        .padding(.bottom, 12)
        .frame(width: MaxTheme.Spacing.railWidth)
        .frame(maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
    }

    /// The avatar's size, capped as `MacRailAvatar` caps it, so its
    /// empty space is exactly its size.
    private var avatarSize: CGFloat {
        min(
            max(appearance.tokens.avatarDiameter, MaxTheme.Spacing.railAvatarMinSize),
            MaxTheme.Spacing.railAvatarSize
        )
    }

    /// One rail icon: a 24 pt glyph, the selected one on a soft circle,
    /// with the destination name as tooltip and accessibility label.
    private func railButton(
        icon: MaxIcon, title: String, identifier: String, isSelected: Bool,
        shortcut: KeyEquivalent?, action: @escaping () -> Void
    ) -> some View {
        let button = MacRailButton(
            icon: icon, title: title, identifier: identifier,
            isSelected: isSelected, action: action
        )
        return Group {
            if let shortcut {
                button.keyboardShortcut(shortcut, modifiers: .command)
            } else {
                button
            }
        }
    }

    /// The needs-you entry at the top of the rail, above the destinations: a
    /// bell with the count when anything waits. A click opens the list sheet.
    private var needsYouButton: some View {
        Button(action: onNeedsYou) {
            ZStack(alignment: .topTrailing) {
                MaxIcon.bell.view(size: MaxTheme.Spacing.railIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(
                        width: MaxTheme.Spacing.railSelectionSize,
                        height: MaxTheme.Spacing.railSelectionSize
                    )
                    .contentShape(Circle())
                if needsYouCount > 0 {
                    MaxTheme.verbatim("\(needsYouCount)", style: .caption, color: .onBadge)
                        .padding(.horizontal, 5)
                        .frame(minWidth: 18, minHeight: 18)
                        .background(MaxTheme.ColorToken.badgeYellow.color, in: Capsule())
                        .accessibilityIdentifier("needs-you-count")
                }
            }
        }
        .buttonStyle(.plain)
        .help(Text(verbatim: NeedsYouCopy.title))
        .accessibilityLabel([NeedsYouCopy.title, needsYouCount > 0 ? "\(needsYouCount)" : nil].compactMap { $0 }.joined(separator: ", "))
        .accessibilityIdentifier("needs-you-row")
    }

    /// The menu at the rail's foot: the app version and Stop everything.
    /// Check for updates joins it when the updater has a screen; until
    /// then nothing dead is shown.
    private var menuButton: some View {
        Menu {
            Text(verbatim: versionLine)
            Divider()
            Button("Stop everything", role: .destructive) {
                onStopEverything?()
            }
            .disabled(onStopEverything == nil)
        } label: {
            MaxIcon.menu.view(size: MaxTheme.Spacing.railIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(
                    width: MaxTheme.Spacing.railSelectionSize,
                    height: MaxTheme.Spacing.railSelectionSize
                )
                .background {
                    if menuHovered {
                        Circle().fill(
                            MaxTheme.ColorToken.surfaceMuted.color.opacity(0.55)
                        )
                    }
                }
                .maxGlassSurface(Circle())
                .contentShape(Circle())
                .accessibilityHidden(true)
        }
        .onHover { menuHovered = $0 }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .help(Text("Menu"))
        .accessibilityLabel(Text("Menu"))
        .accessibilityIdentifier("rail-menu")
    }

    private var versionLine: String {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        return version.map { "Max \($0)" } ?? "Max"
    }
}

/// The rail avatar in its own view: it reads the session's avatar state
/// here, so a run moving on redraws only the avatar, never the rail or
/// the column.
private struct MacRailAvatar: View {
    let session: ChatSession?
    let connectionState: MacConnectionState
    let pendingApprovals: Int
    let showsStatus: Bool
    let isInspectorShown: Bool
    let action: () -> Void
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    @State private var isHovered = false
    @FocusState private var isFocused: Bool

    /// The avatar, capped at the rail size, with the connection dot on
    /// its lower-right edge and the approvals badge above it while
    /// `showsStatus` holds. Clicking it toggles the inspector; the
    /// panel's one trailing-edge toggle is the floating pill over the
    /// chat (`MacInspectorTogglePill`, task 534), which carries the
    /// `inspector-show` / `inspector-hide` identifiers, so the avatar
    /// keeps its own identifier and carries ⌘I from every destination.
    var body: some View {
        Button(action: action) {
            AvatarView(
                state: session?.avatarState ?? .sleeping,
                size: min(
                    max(appearance.tokens.avatarDiameter, MaxTheme.Spacing.railAvatarMinSize),
                    MaxTheme.Spacing.railAvatarSize
                ),
                background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                onReactionFinished: { state in session?.reactionFinished(state) }
            )
            .overlay(alignment: .bottomTrailing) {
                if showsStatus {
                    Circle()
                        .fill(connectionState.dotToken.color)
                        .frame(width: 12, height: 12)
                        .overlay {
                            Circle().strokeBorder(MaxTheme.ColorToken.background.color, lineWidth: 2)
                        }
                        .accessibilityHidden(true)
                }
            }
            .overlay(alignment: .topTrailing) {
                if showsStatus, pendingApprovals > 0 {
                    MaxTheme.verbatim("\(pendingApprovals)", style: .caption, color: .onBadge)
                        .padding(.horizontal, 5)
                        .frame(minWidth: 18, minHeight: 18)
                        .background(MaxTheme.ColorToken.badgeYellow.color, in: Capsule())
                        .offset(x: 6, y: -6)
                        .accessibilityHidden(true)
                }
            }
            .overlay {
                if isHovered || isFocused {
                    Circle().strokeBorder(
                        MaxTheme.ColorToken.controlStroke.color, lineWidth: 1
                    )
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .focused($isFocused)
        .onHover { isHovered = $0 }
        .keyboardShortcut("i", modifiers: .command)
        .help(isInspectorShown ? Text("Hide panel") : Text("Show panel"))
        .accessibilityLabel(avatarLabel)
        .accessibilityIdentifier("rail-avatar")
    }

    private var avatarLabel: String {
        showsStatus && pendingApprovals > 0
            ? String(localized: "Max, \(pendingApprovals) approvals waiting")
            : "Max"
    }
}

/// One rail icon button with its hover and keyboard-focus treatment
/// (task 669): the selected destination is the tinted glass circle of
/// `MacRailGlass`, hover or focus shows a softer `surfaceMuted` circle
/// under the glass, and focus adds a hairline ring so the key loop is
/// visible without the pointer.
private struct MacRailButton: View {
    let icon: MaxIcon
    let title: String
    let identifier: String
    let isSelected: Bool
    let action: () -> Void
    @State private var isHovered = false
    @FocusState private var isFocused: Bool
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        Button(action: action) {
            icon.view(size: MaxTheme.Spacing.railIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(
                    width: MaxTheme.Spacing.railSelectionSize,
                    height: MaxTheme.Spacing.railSelectionSize
                )
                .background {
                    if !isSelected, isEnabled, isHovered || isFocused {
                        Circle().fill(
                            MaxTheme.ColorToken.surfaceMuted.color.opacity(0.55)
                        )
                    }
                }
                .modifier(MacRailGlass(isSelected: isSelected))
                .overlay {
                    if isFocused {
                        Circle().strokeBorder(
                            MaxTheme.ColorToken.controlStroke.color, lineWidth: 1
                        )
                    }
                }
                .contentShape(Circle())
                .accessibilityHidden(true)
        }
        .buttonStyle(.plain)
        .focused($isFocused)
        .onHover { isHovered = $0 }
        .help(Text(verbatim: title))
        .accessibilityLabel(title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier(identifier)
    }
}

/// One rail icon's glass: plain glass for every destination, tinted
/// `surfaceMuted` for the selected one, so selection reads inside the
/// material instead of as a flat fill under it. While Reduce
/// Transparency or Increase Contrast is on, the fallback is the rail's
/// own background for the rest and the muted circle for the selected
/// one, which is the dress the rail wore before glass.
private struct MacRailGlass: ViewModifier {
    let isSelected: Bool

    func body(content: Content) -> some View {
        if isSelected {
            content.maxProminentGlassSurface(
                Circle(), tint: MaxTheme.ColorToken.surfaceMuted.color
            )
        } else {
            content.maxGlassSurface(
                Circle(), fill: .background, border: .background, fallbackShadow: false
            )
        }
    }
}
