import MaxKit
import SwiftUI

/// The detail column for each destination and connection state, split out
/// of `MacRootView.swift` so each file stays under the size rule.
extension MacRootView {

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
        case (.chat, .ready(let session, let live, let desktop, _, let client)):
            liveChat(session: session, live: live, desktop: desktop, client: client)
        case (.goals, .ready(_, _, _, let goals, _)):
            GoalsScreen(session: goals)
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

    /// The chat column with Max's mascot where the window's state puts it:
    /// the inspector while that panel is open, else above the empty chat's
    /// prompt or at the top of the transcript. The two places read the same
    /// panel state, so the mascot moves as the panel opens and closes and
    /// never shows twice (task 537).
    private func chatColumn(session: ChatSession, hasInspector: Bool) -> some View {
        let placement = chatMascotPlacement(
            isChatShown: selection == .chat,
            inspectorIsOpen: hasInspector && showInspector,
            showsEmptyChat: session.showsEmptyChat
        )
        return ChatScreen(
            session: session,
            mascot: placement.flatMap { chatColumnMascot(session: session, placement: $0) },
            mascotPlacement: placement
        )
    }

    /// The mascot while it is in the chat column; nil while the inspector
    /// holds it, because the panel draws its own.
    private func chatColumnMascot(
        session: ChatSession, placement: ChatMascotPlacement
    ) -> AnyView? {
        guard placement != .inspector else { return nil }
        return AnyView(MacMascot(session: session, placement: placement))
    }

    /// The live chat with its inspector. The panel's one toggle sits on the
    /// window toolbar (`MacRootView`), so it stays at the trailing edge in
    /// both states.
    private func liveChat(
        session: ChatSession, live: LiveViewModel, desktop: DesktopLiveViewModel, client: MaxClient
    ) -> some View {
        chatColumn(session: session, hasInspector: true)
            .onChange(of: session.connectionState) { _, state in
                switch state {
                case .lost:
                    switchToOffline(session: session)
                case .staleToken:
                    Task { await connect() }
                case .updateNeeded:
                    // Re-probing lands on the needs-update screen the
                    // version gate shows, naming the side to update.
                    Task { await connect() }
                case .live:
                    break
                }
            }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    ChatShareControl(session: session)
                }
            }
            .inspector(isPresented: $showInspector) {
                MacInspector(
                    panel: $inspectorPanel,
                    isShown: showInspector,
                    live: live,
                    desktop: desktop,
                    client: client,
                    approvalsSession: approvalsSession,
                    chatSession: session,
                    highlightedApprovalID: highlightedApprovalID
                )
                .inspectorColumnWidth(min: 300, ideal: 360)
            }
    }

    /// The chat on its cached history. Its own line under the composer
    /// offers the retry; a retry that reaches maxd turns the session live,
    /// and the root then reconnects fully so Goals and Live come back.
    private func offlineChat(session: ChatSession) -> some View {
        // No inspector here, so the mascot always has its chat place.
        chatColumn(session: session, hasInspector: false)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    ChatShareControl(session: session)
                }
            }
            .onChange(of: session.isConnected) { _, connected in
                if connected { Task { await connect() } }
            }
            .onChange(of: session.connectionState) { _, state in
                if state == .staleToken { Task { await connect() } }
                if case .updateNeeded = state { Task { await connect() } }
            }
    }

    /// The schedules screen, or a short wait while its session is made.
    ///
    /// The design lists Schedules among the inspector segments; it is a
    /// sidebar destination for now, because its rows and create sheet need
    /// more width than the chat inspector gives.
    @ViewBuilder
    var schedulesColumn: some View {
        if let schedulesSession {
            SchedulesScreen(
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
            ActivityScreen(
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
            MacFeedScreen(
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
            MacIdeasScreen(session: ideasSession, onCompose: composeInChat)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// New chat: opens a new conversation in the Chat destination and
    /// refreshes the list, so the chat it replaced shows up there.
    var newChatButton: some View {
        Button {
            startNewChat()
        } label: {
            Label {
                Text("New chat")
            } icon: {
                MaxIcon.squarePen.image
            }
        }
        .keyboardShortcut("n", modifiers: .command)
        .help("New chat")
        .accessibilityLabel("New chat")
    }
    /// The inspector belongs to the chat: its toggle shows while a live chat
    /// is the column on screen, and rides at the trailing edge of the toolbar
    /// in both of the panel's states.
    var showsInspectorToggle: Bool {
        guard selection == .chat, case .ready = connection else { return false }
        return true
    }
    /// The one toolbar toggle for the right panel, at the trailing edge of the
    /// toolbar next to it. The badge counts approvals waiting.
    var inspectorToggle: some View {
        Button {
            toggleInspector()
        } label: {
            Label {
                Text(showInspector ? "Hide panel" : "Show panel")
            } icon: {
                MaxIcon.panelRight.image
            }
        }
        .keyboardShortcut("i", modifiers: [.command, .option])
        .help(showInspector ? "Hide panel" : "Show panel")
        .accessibilityIdentifier(showInspector ? "inspector-hide" : "inspector-show")
        .badge(approvalNotifier.pendingCount)
    }
}
