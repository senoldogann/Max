import MaxKit
import SwiftUI

/// The detail column for each destination and connection state, split out
/// of `MacRootView.swift` so each file stays under the size rule.
extension MacRootView {

    /// The segment on show, from this window's stored choice.
    var inspectorPanel: InspectorPanel {
        get { InspectorPanel(rawValue: storedInspectorPanel) ?? .activity }
        nonmutating set { storedInspectorPanel = newValue.rawValue }
    }

    var inspectorPanelBinding: Binding<InspectorPanel> {
        Binding(get: { inspectorPanel }, set: { inspectorPanel = $0 })
    }

    /// The stored inspector width, for the resize handle to write.
    var inspectorWidthBinding: Binding<Double> {
        Binding(get: { storedInspectorWidth }, set: { storedInspectorWidth = $0 })
    }

    /// The width the inspector shows in this window: the stored width
    /// clamped by `clampedInspectorWidth` (task 797).
    func inspectorWidth(windowWidth: CGFloat, overlays: Bool) -> CGFloat {
        CGFloat(
            clampedInspectorWidth(
                storedInspectorWidth, windowWidth: Double(windowWidth),
                railWidth: Double(MaxTheme.Spacing.railWidth) + 1, overlays: overlays
            )
        )
    }

    /// Approvals waiting whose card is not on screen: the Approvals
    /// segment's badge count (decision 3319). The notifier's count can
    /// lag the transcript, so it never goes below zero.
    var approvalsBadge: Int {
        let onScreen = connection.session.flatMap { session -> String? in
            guard session.pendingCardVisible else { return nil }
            return session.transcript.pendingApproval?.id
        }
        let standsDown = onScreen != nil && onScreen != highlightedApprovalID
        return max(0, approvalNotifier.pendingCount - (standsDown ? 1 : 0))
    }

    /// The column beside the rail, with the floating pills over the chat:
    /// top-right the status pill while the inspector is
    /// closed (its header shows the status while it is open, so the pill
    /// stands down, decision 3317) and the inspector's one toggle at the
    /// trailing edge in both states (task 534). Every content page
    /// sits in the page frame (steps 5 and 6), and the rail avatar's
    /// dot and badge carry the state there.
    var column: some View {
        detail
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(MaxTheme.ColorToken.background.color)
            // The Live segment and the chat's live card never show
            // together (decision 3319).
            .environment(
                \.maxLiveViewShownElsewhere,
                showInspector && inspectorPanel == .live && showsInspectorToggle
            )
            .overlay(alignment: .topTrailing) {
                if selection == .chat {
                    // The status pill and the inspector toggle are
                    // neighbouring glass, so they share one container.
                    MaxGlassContainer(spacing: 8) {
                        HStack(spacing: 8) {
                            if !(showInspector && inspectorAvailable) {
                                MacStatusPill(
                                    session: connection.session,
                                    connectionState: railConnectionState,
                                    pendingApprovals: approvalNotifier.pendingCount,
                                    isInspectorShown: showInspector,
                                    onOpenInspector: toggleInspector,
                                    onOpenApprovals: { openApprovalsPanel(approvalID: nil) },
                                    onReconnect: retry
                                )
                            }
                            if showsInspectorToggle {
                                MacInspectorTogglePill(
                                    isInspectorShown: showInspector, action: toggleInspector
                                )
                            }
                        }
                    }
                    .padding(.trailing, 16)
                    .padding(.top, 12)
                }
            }
    }


    /// The window frame: the rail, the column, and the inspector
    /// (`docs/mac-design.md` step 4). On wide windows the panel (420 pt
    /// until the owner drags its edge, task 797) pushes the column;
    /// below 934 pt it overlays with a scrim that
    /// closes it on a click. `Esc` closes it in both. The panel exists
    /// only while shown and maxd answers, so closing stops the live
    /// streams and a lost engine leaves no stale panel.
    @ViewBuilder
    func windowFrame(width: CGFloat) -> some View {
        let overlays = width < CGFloat(MacInspectorWidth.overlayBreakpoint)
        ZStack(alignment: .trailing) {
            HStack(spacing: 0) {
                MacRail(
                    selection: selection,
                    session: connection.session,
                    connectionState: railConnectionState,
                    pendingApprovals: approvalNotifier.pendingCount,
                    needsYouCount: needsYou?.count ?? 0,
                    // The dot and badge ride the rail mascot wherever
                    // it shows, so the state has one home in every
                    // connection state (task 795).
                    showsAvatarStatus: railMascotIsShown,
                    showsMascot: railMascotIsShown,
                    canStartNewChat: sideChatListAvailable,
                    onSelect: { selection = $0 },
                    onSearch: toggleCommandPalette,
                    onNewChat: startNewChat,
                    onAvatarEditName: openMemoryPanel,
                    onAvatarApprovals: openApprovalsSegment,
                    onToggleInspector: toggleInspector,
                    onNeedsYou: openNeedsYou,
                    onStopEverything: stopEverythingAction,
                    onSettings: { showSettings.toggle() }
                )
                Rectangle()
                    .fill(MaxTheme.ColorToken.separator.color)
                    .frame(width: 1)
                    .accessibilityHidden(true)
                VStack(spacing: 0) {
                    // Refused shares at the top of the column, in
                    // flow so the floating pills move with it, and
                    // in the active window only: the coordinator
                    // is the app's one, and the row is one place.
                    if scenePhase == .active {
                        RefusedShareRow(coordinator: shareDrain)
                    }
                    column
                }
                if showInspector, inspectorAvailable, !overlays {
                    Rectangle()
                        .fill(MaxTheme.ColorToken.separator.color)
                        .frame(width: 1)
                        .accessibilityHidden(true)
                    inspectorPanelView(
                        width: inspectorWidth(windowWidth: width, overlays: false),
                        windowWidth: width, overlays: false
                    )
                        .transition(inspectorTransition)
                }
            }
            if showInspector, inspectorAvailable, overlays {
                Color.black.opacity(MaxTheme.Shadow.modalScrimOpacity)
                    .ignoresSafeArea()
                    .onTapGesture { showInspector = false }
                    .maxPointerCursor()
                    .accessibilityLabel(Text("Hide panel"))
                    .accessibilityIdentifier("inspector-scrim")
                    .transition(.opacity)
                inspectorPanelView(
                    width: inspectorWidth(windowWidth: width, overlays: true),
                    windowWidth: width, overlays: true
                )
                .shadow(
                    color: .black.opacity(MaxTheme.Shadow.modalOpacity),
                    radius: MaxTheme.Shadow.modalRadius, x: -MaxTheme.Shadow.modalY
                )
                .transition(inspectorTransition)
            }
            if showSettings {
                MacSettingsCard(dependencies: settingsDependencies) {
                    showSettings = false
                }
            }
            if showInspector, inspectorAvailable, !showSettings {
                // `Esc` closes the panel, wherever focus sits in it.
                Button("") { showInspector = false }
                    .keyboardShortcut(.cancelAction)
                    .frame(width: 0, height: 0)
                    .opacity(0)
                    .accessibilityHidden(true)
            }
        }
        .modifier(ApprovalSettingsRoute(presented: $showSettings))
        .animation(
            reduceMotion ? nil : .easeOut(duration: 0.2), value: showInspector
        )
        .animation(
            reduceMotion ? nil : .easeOut(duration: 0.2), value: showSettings
        )
    }

    private var inspectorTransition: AnyTransition {
        reduceMotion ? .opacity : .move(edge: .trailing).combined(with: .opacity)
    }

    /// The inspector itself, while maxd answers; nothing otherwise.
    /// The resize handle rides its leading edge, half over the column
    /// it pushes or overlays, so the grip sits on the seam.
    @ViewBuilder
    private func inspectorPanelView(
        width: CGFloat, windowWidth: CGFloat, overlays: Bool
    ) -> some View {
        if case .ready(let session, let live, let desktop, _, let client) = connection {
            MacInspector(
                panel: inspectorPanelBinding,
                isShown: showInspector,
                connectionState: railConnectionState,
                approvalsBadge: approvalsBadge,
                live: live,
                desktop: desktop,
                client: client,
                activitySession: activitySession,
                schedulesSession: schedulesSession,
                approvalsSession: approvalsSession,
                librarySession: librarySession,
                memoryDocuments: memoryDocuments,
                chatSession: session,
                // The large mascot moves into the inspector header
                // while the panel is open over the chat (task 897);
                // off the chat the rail mascot is the one.
                showsMascot: selection == .chat,
                highlightedApprovalID: highlightedApprovalID,
                onClose: { showInspector = false },
                onOpenApproval: openApprovalFromActivity,
                onOpenConversation: { openSideChat($0, libraryTarget: $1) },
                onOpenSchedules: { selection = .schedules },
                viewerState: liveViewerState
            )
            .frame(width: width)
            .frame(maxHeight: .infinity)
            .overlay(alignment: .leading) {
                MacInspectorResizeHandle(
                    width: inspectorWidthBinding,
                    displayedWidth: Double(width),
                    windowWidth: windowWidth, overlays: overlays
                )
                .offset(x: -6)
            }
        }
    }

    @ViewBuilder
    var detail: some View {
        switch (selection, connection) {
        case (_, .starting):
            MacStartingScreen()
        case (.activity, .ready(_, _, _, _, _)):
            activityColumn
        case (.feed, .ready(_, _, _, _, _)):
            feedColumn
        case (.ideas, .ready(_, _, _, _, _)):
            ideasColumn
        case (.chat, .ready(let session, _, _, _, _)):
            liveChat(session: session)
        case (.goals, .ready(_, _, _, let goals, _)):
            MacGoalsPage(session: goals, onCompose: composeInChat)
        case (.schedules, .ready(_, _, _, _, _)):
            schedulesColumn
        case (.chat, .offline(let session)):
            offlineChat(session: session)
        case (_, .needsUpdate(let side)):
            MacUpdateScreen(side: side, isRetrying: isRetrying, onTryAgain: retry)
        case (_, .unavailable(let problem)):
            MacNotRunningScreen(problem: problem, isRetrying: isRetrying, onTryAgain: retry)
        // The list sessions are kept while maxd is only away, so these two
        // keep their rows; a fresh session from the reconnect loads them
        // again (task 304).
        case (.activity, .offline(_)):
            if activitySession == nil { notRunning } else { activityColumn }
        case (.schedules, .offline(_)):
            if schedulesSession == nil { notRunning } else { schedulesColumn }
        case (_, .offline(_)):
            notRunning
        default:
            // No destination is selected; every listed destination is built.
            Color.clear
        }
    }

    /// The screen for a destination with nothing to show while maxd is
    /// away: why it is away and the way back.
    private var notRunning: some View {
        MacNotRunningScreen(problem: .notAnswering, isRetrying: isRetrying, onTryAgain: retry)
    }

    /// Whether the chat column itself is on screen: the chat
    /// destination with a live or cached session. On the starting,
    /// update and not-running screens no chat mascot shows, so the
    /// rail keeps its own (task 795).
    private var railMascotIsShown: Bool {
        railShowsMascot(isChatShown: chatColumnIsShown)
    }

    private var chatColumnIsShown: Bool {
        guard selection == .chat else { return false }
        switch connection {
        case .ready, .offline: return true
        case .starting, .needsUpdate, .unavailable: return false
        }
    }

    /// The chat column with the mascot in the chat while the
    /// inspector is closed (task 854): the middle of an empty chat
    /// or the top centre of one with messages. While the inspector
    /// is open the mascot sits in its header instead (task 897), so
    /// the placement names that place and the column draws none.
    /// The rail mascot stands down, so it never shows twice.
    private func chatColumn(session: ChatSession) -> some View {
        let placement = chatMascotPlacement(
            isChatShown: selection == .chat,
            showsEmptyChat: session.showsEmptyChat,
            isInspectorShown: showInspector && inspectorAvailable
        )
        // The Mac chat has no title header (one place per thing), so
        // the column itself carries which chat is open: UI tests read
        // `chat-title-<id>` to prove Return opened the chosen chat
        // (task 856).
        return ChatScreen(session: session, mascotPlacement: placement)
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier(
                session.openConversationID.map { "chat-title-\($0)" } ?? "chat-title"
            )
    }

    /// The live chat: no toolbar of its own, the root frame's floating
    /// pill toggles the inspector in both states (task 534).
    private func liveChat(session: ChatSession) -> some View {
        // Connection moves are promoted by the stable root
        // (`MacRootView`), so recovery is seen from every destination
        // (task 728, item 2).
        chatColumn(session: session)
    }

    /// The chat on its cached history. Its own line under the composer
    /// offers the retry; a retry that reaches maxd turns the session live,
    /// and the root then reconnects fully so Goals and Live come back.
    private func offlineChat(session: ChatSession) -> some View {
        // No inspector here, so an empty chat centres its mascot. The
        // retry that reaches maxd is promoted by the stable root, so
        // Goals and Live come back even from another destination
        // (task 728, item 2).
        chatColumn(session: session)
    }

    /// The schedules screen, or a short wait while its session is made.
    ///
    /// The design lists Schedules among the inspector segments; it is a
    /// rail destination too, because its rows and create sheet need
    /// more width than the chat inspector gives.
    @ViewBuilder
    var schedulesColumn: some View {
        if let schedulesSession {
            MacSchedulesPage(
                session: schedulesSession,
                onOpenConversation: { openSideChat($0) }
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The activity screen, or a short wait while its session is made.
    @ViewBuilder
    var activityColumn: some View {
        if let activitySession {
            MacActivityPage(
                session: activitySession,
                onOpenApproval: openApprovalFromActivity,
                onOpenConversation: { openSideChat($0) }
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The feed screen, or a short wait while its session is made.
    @ViewBuilder
    var feedColumn: some View {
        if let feedSession {
            MacFeedPage(
                session: feedSession,
                onOpenConversation: { openSideChat($0, runID: $1) },
                onOpenSchedules: { selection = .schedules }
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The ideas screen, or a short wait while its session is made.
    @ViewBuilder
    var ideasColumn: some View {
        if let ideasSession {
            MacIdeasPage(session: ideasSession, onCompose: composeInChat, onStart: composeInNewChat)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The inspector belongs to the chat: its toggle shows while a live chat
    /// is the column on screen, and rides at the trailing edge of the column
    /// in both of the panel's states (task 534).
    var showsInspectorToggle: Bool {
        guard selection == .chat, case .ready = connection else { return false }
        return true
    }
}
