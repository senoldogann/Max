import SwiftUI
import MaxKit

/// The main chrome of every iPhone screen: the menu circle on the left, the avatar with its
/// name pill in the center, and the context circle on the right.
///
/// The chrome sits over a tight top safe-area bar (`TopChromeBar`), never in a toolbar band. The
/// system toolbar clips the 80 pt avatar to its own bar height and draws its glass capsule behind
/// the circles, which gives them a second ring. The bar keeps the avatar's square below the status
/// bar, above the scrolling content; its jumps and rings may draw higher, unclipped.
///
/// The chrome has no background of its own: the content scrolls under it, and each screen
/// softens its top edge (`scrollEdgeEffectStyle(.soft, for: .top)`). The edge effect only
/// draws under a safe-area bar, never under a plain inset, which is why this is a bar. The
/// circles and the name pill are Liquid Glass from the shared MaxKit dress,
/// so they stay legible over any content, in light and dark; Reduce
/// Transparency and Increase Contrast fall back to the opaque `surface` fill.
/// See `docs/design/chrome.md`, "Main chrome".
struct MainScreenChrome: ViewModifier {

    /// The open chat, whose run the avatar and the name pill follow; nil
    /// without a connection.
    let chatSession: ChatSession?
    /// Whether the app has a live connection; without one the pill says so.
    let isConnected: Bool
    let contextIcon: MaxIcon
    let contextLabel: String
    let onMenu: () -> Void
    /// Opens the profile from the context circle, and from the avatar
    /// menu. Nil while the app has no live connection: the profile would
    /// only repeat that, so the circle hides and the avatar is not a
    /// button.
    let onContext: (() -> Void)?
    /// The avatar menu's "Soul and Memory": opens the profile on Soul and
    /// Memory, the existing surface for who Max is (see `AvatarMenu`).
    /// Nil together with `onContext`.
    let onEditName: (() -> Void)?
    /// The chat screen's context circle is a menu: share the chat, or
    /// open the profile it would otherwise open. The avatar's menu
    /// offers the profile either way.
    let sharesChat: Bool

    /// Told where the chrome ends, so the report toast floats under it.
    @Environment(ReportToastAnchor.self) private var toastAnchor: ReportToastAnchor?
    /// The open drawer hides the chrome, so only the dimmed content strip shows beside it.
    @Environment(\.maxIsBehindDrawer) private var isBehindDrawer

    /// The chrome leaves VoiceOver's reach while the drawer covers it. Each
    /// circle is hidden on its own as well as with the bar around it: a
    /// control that was just used stayed in the tree under a hidden container.
    private var isCovered: Bool {
        DrawerCoveredControl.topChrome.isCovered(drawerOpen: isBehindDrawer)
    }

    func body(content: Content) -> some View {
        content
            .topChromeBar {
                chrome
                    .opacity(isCovered ? 0 : 1)
                    .accessibilityHidden(isCovered)
                    .onGeometryChange(for: CGFloat.self, of: { $0.frame(in: .global).maxY }) { bottom in
                        toastAnchor?.chromeBottom = bottom
                    }
            }
            // The empty navigation bar would add a band above the chrome.
            .toolbar(.hidden, for: .navigationBar)
    }

    private var chrome: some View {
        MaxGlassContainer {
            ZStack(alignment: .top) {
                HStack(spacing: 0) {
                    CircleIconButton(
                        icon: .drawerMenu,
                        label: String(localized: "Open the menu"),
                        diameter: MaxTheme.Spacing.chromeButtonSize,
                        wearsGlass: true,
                        action: onMenu
                    )
                    .accessibilityHidden(isCovered)
                    .accessibilityIdentifier("chrome-open-menu")
                    Spacer(minLength: MaxTheme.Spacing.screenMargin)
                    if sharesChat, let chatSession {
                        // The watch button, left of the context circle: it
                        // appears while this chat's run uses the browser or
                        // the Mac, and opens the full live viewer.
                        WatchLiveButton(session: chatSession)
                            .accessibilityHidden(isCovered)
                    }
                    if let onContext {
                        if sharesChat, let chatSession {
                            chatContextMenu(onOpenProfile: onContext)
                                .accessibilityHidden(isCovered)
                        } else {
                            CircleIconButton(
                                icon: contextIcon,
                                label: contextLabel,
                                diameter: MaxTheme.Spacing.chromeButtonSize,
                                wearsGlass: true,
                                action: onContext
                            )
                            .accessibilityHidden(isCovered)
                            .accessibilityIdentifier("chrome-context")
                        }
                    }
                }
                // The identity is hidden on its own under the top chrome's
                // case, like each circle beside it (task 656).
                ChatTopBarIdentity(
                    chatSession: chatSession, isConnected: isConnected,
                    onOpen: onContext, onEditName: onEditName
                )
                .accessibilityHidden(isCovered)
            }
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, MaxTheme.Spacing.chromeTopPadding)
        .padding(.bottom, MaxTheme.Spacing.chromeBottomPadding)
    }

    /// The chat's trailing circle as a menu: share the open chat as text,
    /// or open the profile the plain circle opens.
    private func chatContextMenu(onOpenProfile: @escaping () -> Void) -> some View {
        Menu {
            if let chatSession {
                ChatShareControl(session: chatSession)
            }
            Button(contextLabel) { onOpenProfile() }
                .accessibilityIdentifier("chrome-context-open-profile")
        } label: {
            CircleIconLabel(
                icon: contextIcon, diameter: MaxTheme.Spacing.chromeButtonSize,
                wearsGlass: true
            )
                .frame(
                    minWidth: MaxTheme.Spacing.minTouchTarget,
                    minHeight: MaxTheme.Spacing.minTouchTarget
                )
        }
        .menuStyle(.button)
        .buttonStyle(MaxIconButtonStyle.chrome)
        .accessibilityLabel(String(localized: "Chat options"))
        .accessibilityIdentifier("chrome-context")
    }
}

/// A top safe-area bar that reserves the chrome's height and draws the chrome over it.
///
/// The bar is what makes the scroll view draw its soft edge under the chrome, but its container
/// clips whatever draws above it, and the avatar's jumps, rings and sparkles draw past the
/// avatar's square (`AvatarFraming`). So the bar holds only clear space of the chrome's measured
/// height, and the chrome itself is an overlay at the same place, where nothing clips it.
struct TopChromeBar<Chrome: View>: ViewModifier {
    @ViewBuilder let chrome: () -> Chrome
    @State private var height: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .safeAreaBar(edge: .top, spacing: 0) {
                Color.clear
                    .frame(height: height)
                    .allowsHitTesting(false)
            }
            .overlay(alignment: .top) {
                chrome()
                    .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { height = $0 }
            }
    }
}

extension View {
    /// Puts `chrome` in a top bar that never clips it (see `TopChromeBar`).
    func topChromeBar<Chrome: View>(@ViewBuilder _ chrome: @escaping () -> Chrome) -> some View {
        modifier(TopChromeBar(chrome: chrome))
    }
}

extension View {
    /// Puts the main chrome on a screen that sits in a `NavigationStack`.
    func mainScreenChrome(
        chatSession: ChatSession?,
        isConnected: Bool,
        contextIcon: MaxIcon,
        contextLabel: String,
        sharesChat: Bool,
        onMenu: @escaping () -> Void,
        onContext: (() -> Void)?,
        onEditName: (() -> Void)?
    ) -> some View {
        modifier(
            MainScreenChrome(
                chatSession: chatSession,
                isConnected: isConnected,
                contextIcon: contextIcon,
                contextLabel: contextLabel,
                onMenu: onMenu,
                onContext: onContext,
                onEditName: onEditName,
                sharesChat: sharesChat
            )
        )
    }
}

/// The chrome's avatar and name pill for the open chat.
///
/// The transcript is read here, not in the root or the chrome, so a run
/// moving on redraws only this view, never the tabs and screens around it.
struct ChatTopBarIdentity: View {

    let chatSession: ChatSession?
    let isConnected: Bool
    let onOpen: (() -> Void)?
    let onEditName: (() -> Void)?

    var body: some View {
        TopBarIdentity(
            avatarState: avatarState, statusLine: statusLine, onOpen: onOpen,
            onEditName: onEditName,
            onCaptionTap: chatSession.map { session in { session.scrollToPendingCard() } },
            onReactionFinished: { state in chatSession?.reactionFinished(state) }
        )
    }

    /// The chat session's live state, sleeping without a connection.
    private var avatarState: AvatarState {
        chatSession?.avatarState ?? .sleeping
    }

    /// "Not connected" while the app has no live connection, else what the
    /// open chat's run is doing.
    private var statusLine: ChatStatusLine? {
        guard isConnected else { return .notConnected }
        guard let chatSession else { return nil }
        return chatStatusLine(
            for: chatSession.transcript, pendingCardVisible: chatSession.pendingCardVisible,
            locale: .current
        )
    }
}

extension ChatStatusLine {
    /// The status under the name pill while the app has no live connection.
    static var notConnected: ChatStatusLine {
        ChatStatusLine(
            text: String(localized: "Not connected"), needsApproval: false,
            scrollsToPendingCard: false
        )
    }
}

/// The header avatar (80 pt by default) and the name pill that tucks under the elf's feet.
///
/// The pill is one rounded shape: "Max" on the first line and, while there is something to
/// say, the status on a second line in `caption`. Its layout height is always the one-line
/// pill's, and the second line grows downward over the content, so a status coming and going
/// never moves the screen under the chrome. A long status is capped at 240 pt and truncates in
/// the middle, so a long host never runs under the circles.
struct TopBarIdentity: View {

    let avatarState: AvatarState
    let statusLine: ChatStatusLine?
    /// Opens the profile from the avatar menu; nil leaves the avatar a
    /// plain picture.
    let onOpen: (() -> Void)?
    /// The avatar menu's "Soul and Memory"; nil with `onOpen`.
    let onEditName: (() -> Void)?
    /// Scrolls to the pending card; only the waiting caption calls it,
    /// and only while that caption shows (decision 3317).
    let onCaptionTap: (() -> Void)?
    /// Called when a one-shot reaction's clip ends; a plain picture drops it.
    var onReactionFinished: (AvatarState) -> Void = { _ in }
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    /// The open drawer covers the identity; the avatar and the waiting
    /// caption leave the accessibility tree at their own leaves under the
    /// top chrome's case, and the name pill's text under its own case, not
    /// only with the chrome around them (task 656). Outside the chrome (the
    /// token-rejected screen) this stays false.
    @Environment(\.maxIsBehindDrawer) private var isBehindDrawer

    private var isCovered: Bool {
        DrawerCoveredControl.topChrome.isCovered(drawerOpen: isBehindDrawer)
    }

    private var isNamePillTextCovered: Bool {
        DrawerCoveredControl.namePillText.isCovered(drawerOpen: isBehindDrawer)
    }


    var body: some View {
        VStack(spacing: -MaxTheme.Spacing.namePillOverlap) {
            avatar
                .accessibilityHidden(isCovered)
            pill(status: nil)
                .hidden()
                .overlay(alignment: .top) {
                    pill(status: statusLine)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(width: MaxTheme.Spacing.phoneStatusPillMaxWidth, alignment: .top)
                }
        }
        .fixedSize()
    }

    /// Tapping the avatar opens its menu (Soul and Memory, background color,
    /// the profile); the waiting caption below it is its own button, so
    /// the two taps never fight over the pill.
    @ViewBuilder
    private var avatar: some View {
        // A reaction ends its own one-shot state here, so the avatar
        // returns to what the run is doing once it has played.
        // The size and disc come from Appearance settings.
        let picture = AvatarView(
            state: avatarState,
            size: appearance.tokens.avatarDiameter,
            background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
            onReactionFinished: onReactionFinished
        )
        if let onOpen, let onEditName {
            AvatarMenu(onEditName: onEditName, onOpenProfile: onOpen) {
                // The picture is the menu's only content, so the label
                // goes on it too: iOS builds the menu button's element
                // from its label view (see ScheduleRow).
                picture.accessibilityLabel(Text(identityLabel))
            }
            .accessibilityLabel(Text(identityLabel))
            .accessibilityHint(Text("Soul, memory and avatar background"))
            .accessibilityIdentifier("chrome-avatar-menu")
        } else {
            picture
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(identityLabel))
        }
    }

    /// VoiceOver reads the name with the status, so an approval the
    /// owner cannot see is still announced.
    private var identityLabel: String {
        if let statusLine { return "Max, \(statusLine.text)" }
        return "Max"
    }

    /// The pill: the name, and the status under it when there is one, in
    /// `link` while a run waits on the owner. With one line its 16 pt corners
    /// make it a capsule.
    private func pill(status: ChatStatusLine?) -> some View {
        VStack(spacing: 1) {
            MaxTheme.text("Max", style: .namePill)
                .lineLimit(1)
                .accessibilityHidden(isNamePillTextCovered)
            if let status {
                caption(status)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .maxGlassSurface(
            RoundedRectangle(cornerRadius: 16, style: .continuous), interactive: false
        )
    }

    /// The status line. The waiting caption is a button that scrolls to
    /// the pending card it stands for; any other status is plain text.
    @ViewBuilder
    private func caption(_ status: ChatStatusLine) -> some View {
        // An active run's words wear the white shimmer (task 902);
        // the waiting and disconnected lines stay plain.
        let text = Group {
            if status.isRunActive {
                RunStatusText(text: status.text, style: .caption, isRunActive: true)
            } else {
                MaxTheme.verbatim(
                    status.text, style: .caption,
                    color: status.needsApproval ? .link : .textSecondary
                )
                .lineLimit(1)
                .truncationMode(.middle)
            }
        }
        if status.scrollsToPendingCard, let onCaptionTap {
            Button(action: onCaptionTap) { text }
                .buttonStyle(MaxPressedOpacityStyle())
                .accessibilityLabel(Text(status.text))
                .accessibilityHint(Text("Scrolls to the card"))
                .accessibilityHidden(isCovered)
                .accessibilityIdentifier("chrome-waiting-caption")
        } else {
            text
                .accessibilityHidden(isNamePillTextCovered)
        }
    }
}

/// The chrome's watch button: a `circle-play` circle that appears while
/// the open chat's run uses the browser or the Mac, and opens the full
/// live viewer. The transcript is read here, not in the chrome, so a run
/// moving on redraws only this button. Hidden with the rest of the chrome
/// while the drawer covers it, by the caller.
struct WatchLiveButton: View {
    let session: ChatSession

    var body: some View {
        if liveWatchKind(for: session.transcript) != nil {
            CircleIconButton(
                icon: .circlePlay,
                label: String(localized: "Watch live"),
                diameter: MaxTheme.Spacing.chromeButtonSize,
                wearsGlass: true
            ) {
                session.requestLiveViewer()
            }
            .accessibilityIdentifier("chrome-watch-live")
            .padding(.trailing, 8)
        }
    }
}
