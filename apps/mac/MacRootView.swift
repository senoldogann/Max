import CoreSpotlight
import Foundation
import MaxKit
import SwiftUI

/// `NavigationSplitView` with the destinations in the sidebar and the chat in the detail column.
///
/// The window toolbar has no title and no background on every destination:
/// each page carries its own title, and the content scrolls under the
/// toolbar's buttons with the soft scroll edge, as on the iPhone.
struct MacRootView: View {
    /// Internal, not private, because the detail columns live in
    /// `MacRootView+Columns.swift`; the sessions below are too.
    @State var selection: Destination? = .chat
    @State var connection: MacConnection = .starting
    @State private var isConnecting = false
    @State private var reconnectWhenIdle = false
    @State var activitySession: ActivitySession?
    @State var feedSession: FeedSession?
    @State var ideasSession: IdeasSession?
    @State var schedulesSession: SchedulesSession?
    @State var approvalsSession: ApprovalsSession?
    /// Scroll the approvals panel to this request, if any.
    @State var highlightedApprovalID: String?
    /// The app's shared approval notifier.
    let approvalNotifier: ApprovalNotifier
    /// Questions the quick-ask panel sent. The chat sends the waiting one
    /// as soon as it has a connected session.
    let quickAsk: PendingQuickAskStore
    let engineConnectionGeneration: Int
    /// The app's problem-report center: the root keeps its context
    /// current and flushes its outbox whenever Max is usable.
    let reportCenter: MacReportCenter
    @State private var sideChatList: SideChatList?
    @State private var chatSearchText = ""
    /// Offers the open chat or the current page to the iPhone.
    @State private var handoff = MacHandoff()
    /// Keeps Spotlight in step with the chats the side list loads.
    @State private var spotlightIndex = SpotlightChatIndex(sink: CoreSpotlightChatIndex())
    @State var isRetrying = false
    @Binding var showInspector: Bool
    @Binding var inspectorPanel: InspectorPanel

    var body: some View {
        NavigationSplitView {
            sidebar
        } detail: {
            detail
                .background(MaxTheme.ColorToken.background.color)
        }
        .toolbar(removing: .title)
        .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
        // The toolbar shows no title, but the Window menu and Mission
        // Control still name the page.
        .navigationTitle(Text(verbatim: selection?.title ?? "Max"))
        .toolbar {
            // The toolbar reads from the window title out: New chat, then the
            // inspector's toggle declared last, so it sits at the trailing
            // edge beside the panel it opens in both of its states (task 534).
            ToolbarItem(placement: .primaryAction) {
                if sideChatList != nil {
                    newChatButton
                }
            }
            ToolbarItem(placement: .primaryAction) {
                if showsInspectorToggle {
                    inspectorToggle
                }
            }
        }
        .task(id: engineConnectionGeneration) {
            if isConnecting { reconnectWhenIdle = true } else { await connect() }
        }
        .onDisappear { reconnectWhenIdle = false }
        .onAppear {
            Task { await reloadSideChats() }
            if approvalNotifier.consumeOpenRequest() {
                openApprovalsPanel(approvalID: nil)
            }
            if let request = approvalNotifier.consumeRunOpenRequest() {
                openSideChat(request.conversationID, runID: request.runID)
            }
        }
        .modifier(MacScreenDiagnostics(selection: selection))
        .maxDeepLinkHandler(handleDeepLink)
        .modifier(MacReportHooks(center: reportCenter, connection: connection, selection: selection))
        .onChange(of: approvalNotifier.openRequestCount) { _, _ in
            _ = approvalNotifier.consumeOpenRequest()
            openApprovalsPanel(approvalID: nil)
        }
        .onChange(of: quickAsk.revision, initial: true) { _, _ in
            sendQuickAskQuestion()
        }
        .onChange(of: connection.session.map { ObjectIdentifier($0) }) { _, _ in
            sendQuickAskQuestion()
        }
        .onChange(of: approvalNotifier.runOpenRequestCount) { _, _ in
            if let request = approvalNotifier.consumeRunOpenRequest() {
                openSideChat(request.conversationID, runID: request.runID)
            }
        }
        .onChange(of: approvalNotifier.decisionCount) { _, _ in
            Task { await approvalsSession?.load() }
        }
        // A send finished (or its chat was left): titles and previews moved.
        .modifier(ChatRunFinishedHook(session: connection.session) {
            Task { await reloadSideChats() }
        })
        .modifier(
            MacHandoffPublisher(
                handoff: handoff,
                selection: selection,
                conversationID: connection.session?.openConversationID
            )
        )
        // A continuation the owner picks on the iPhone, or on this Mac's own
        // offer coming back: both carry the same route.
        .onContinueUserActivity(MaxHandoffActivity.chat) { continueHandoff($0) }
        .onContinueUserActivity(MaxHandoffActivity.screen) { continueHandoff($0) }
        // A chat result the owner taps in Spotlight.
        .onContinueUserActivity(CSSearchableItemActionType) { activity in
            if let id = activity.maxSpotlightConversationID { openSideChat(id) }
        }
    }

    // MARK: - Sidebar

    private var sidebar: some View {
        List {
            Section {
                ForEach(Destination.allCases) { destination in
                    MacDestinationRow(
                        destination: destination,
                        isSelected: isDestinationSelected(destination)
                    ) {
                        selection = destination
                    }
                }
            }
            if let sideChatList {
                Section {
                    MacSidebarChats(
                        list: sideChatList,
                        searchText: $chatSearchText,
                        selectedChatID: selectedChatID,
                        onOpen: { openSideChat($0) },
                        onRename: renameSideChat,
                        onDelete: deleteSideChat
                    )
                } header: {
                    MaxTheme.text("Chats", style: .sectionHeader)
                }
            }
        }
        .safeAreaInset(edge: .top) {
            MacSidebarLiveIdentity(session: connection.session)
        }
        // Settings stays at the foot of the sidebar while the chats scroll
        // above it, the way the avatar stays at the top (task 534).
        .safeAreaInset(edge: .bottom) {
            MacSidebarSettingsRow()
        }
        // Side chats scroll under the avatar and the Settings row; the soft
        // edges fade them instead of cutting them off.
        .scrollEdgeEffectStyle(.soft, for: [.top, .bottom])
        .navigationSplitViewColumnWidth(min: 220, ideal: 240)
    }



    /// The open chat while Chat shows, so its row in the list carries the
    /// selection; nil on every other destination.
    private var selectedChatID: String? {
        guard selection == .chat else { return nil }
        return connection.session?.openConversationID
    }

    /// One selection in the sidebar at a time: on Chat, the open chat's row
    /// is selected when the list holds it, and the Chat row only for a new
    /// chat that is not in the list yet.
    private func isDestinationSelected(_ destination: Destination) -> Bool {
        guard destination == selection else { return false }
        guard destination == .chat, let selectedChatID else { return true }
        return !(sideChatList?.rows.contains { $0.id == selectedChatID } ?? false)
    }

    /// Reloads the side chats without changing the search. The open chat
    /// stays in the list, where it is marked as selected.
    private func reloadSideChats() async {
        await sideChatList?.load(openConversationID: nil, query: chatSearchText)
        await indexChatsForSpotlight()
    }

    /// Makes Spotlight hold exactly the chats the side list holds: the open
    /// one is in that list, so it is findable too. A search narrows the list
    /// to its matches, and the list is not there before the first connect;
    /// neither is the set of chats Max has, so neither is indexed.
    private func indexChatsForSpotlight() async {
        guard sideChatList != nil, sideChatSearchQuery(chatSearchText) == nil else { return }
        let now = Date()
        let chats = (sideChatList?.rows ?? []).compactMap { spotlightChat(from: $0, now: now) }
        await spotlightIndex.replaceAll(with: chats)
    }

    /// Opens one side chat in the Chat destination, then reloads so its
    /// title and preview are current.
    func openSideChat(_ id: String, runID: String? = nil) {
        selection = .chat
        Task {
            await connection.session?.open(conversationID: id, scrollToRunID: runID)
            await reloadSideChats()
        }
    }

    /// Switches to the Chat destination with `text` in the composer for
    /// the owner to edit and send, from a clicked idea.
    func composeInChat(_ text: String) {
        selection = .chat
        connection.session?.insertIntoComposer(text)
    }

    /// Sends the question the quick-ask panel left, in the open chat, once
    /// the chat has a session. Before that (maxd still starting) the
    /// question waits in the store, so it is neither lost nor sent twice.
    /// The Chat destination shows the message and its reply; when the
    /// composer holds the owner's own draft the question joins it there
    /// instead (see `ChatSession.sendQuickAsk(_:language:)`).
    private func sendQuickAskQuestion() {
        guard let session = connection.session, let submission = quickAsk.take() else { return }
        selection = .chat
        Task {
            await session.sendQuickAsk(
                submission.question,
                language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
            )
            await reloadSideChats()
        }
    }

    /// Starts a new chat in the Chat destination and refreshes the list, so
    /// the chat it replaced shows up there once it has a message.
    /// Internal, not private, because the toolbar buttons live in
    /// `MacRootView+Columns.swift`.
    func startNewChat() {
        selection = .chat
        connection.session?.startNewConversation()
        Task {
            await reloadSideChats()
        }
    }

    /// The list owns the reload and any rename failure.
    private func renameSideChat(id: String, title: String) {
        Task { await sideChatList?.rename(id: id, title: title) }
    }

    /// Deletes one chat; when it was the open one, the session opens the
    /// newest remaining chat or a new one, and the list reloads so the
    /// open chat's row is marked again. The session knows the delete is
    /// this device's own before it starts, so a 404 for the chat meanwhile
    /// never says another device deleted it.
    private func deleteSideChat(id: String) {
        connection.session?.deletionStarted(id: id)
        Task {
            if await sideChatList?.delete(id: id) == true {
                await connection.session?.conversationWasDeleted(id: id)
                await reloadSideChats()
            } else {
                connection.session?.deletionFailed(id: id)
            }
        }
    }

    // MARK: - Connection

    /// Opens maxd and starts the chat; the chat's first round is the one
    /// version check, and only an agreeing engine gets the other sessions.
    ///
    /// A second call while one is in flight is a no-op. What the chat being
    /// replaced hands over is `ChatSession.handover()`: read before the
    /// connect to prepare the new chat's start (an owner on a new chat
    /// stays on one), and again after it to finish, so text typed while
    /// maxd was coming back is kept too.
    func connect() async {
        guard !isConnecting else { return }
        isConnecting = true
        defer {
            isConnecting = false
            // An engine change can cancel this task before its replacement can connect.
            if reconnectWhenIdle {
                reconnectWhenIdle = false
                Task { await connect() }
            }
        }
        let next = await MacConnection.connect(handover: connection.session?.handover())
        guard !Task.isCancelled else {
            // The connect already started this chat; a discarded one must not keep polling.
            next.session?.stopWatching()
            return
        }
        switch next {
        case .ready(_, _, _, _, let client):
            activitySession = ActivitySession(client: client, limit: 50)
            feedSession = FeedSession(client: client, limit: 50)
            ideasSession = IdeasSession(client: client)
            schedulesSession = SchedulesSession(client: client)
            approvalsSession = ApprovalsSession(client: client)
            sideChatList = SideChatList(client: client)
        case .offline:
            // maxd is only away: the list sessions are kept, so an open
            // editor sheet keeps the draft the owner typed while it
            // restarts (task 304). The next ready connect rebuilds them.
            break
        case .starting, .needsUpdate, .unavailable:
            dropSessions()
        }
        let handover = connection.session?.handover()
        connection.session?.stopWatching()
        // The new chat started inside the connect, and its watch runs whether
        // or not Max is frontmost: its poll is loopback, and the scene phase
        // here reads background even with the window on screen.
        connection = next
        if let handover {
            next.session?.finish(replacing: handover)
        }
        await reloadSideChats()
    }

    /// Runs the launch check again without overlapping a retry.
    func retry() {
        guard !isRetrying else { return }
        isRetrying = true
        Task {
            await connect()
            isRetrying = false
        }
    }

    /// Moves a live chat that lost maxd to the offline state: the other
    /// destinations show why they have nothing, and the chat keeps its
    /// session, so the draft and the transcript survive the move.
    ///
    /// The list sessions are kept too. The schedule editor sheet is
    /// presented by `SchedulesScreen`, so dropping its session would close
    /// the sheet and lose the draft the owner typed while maxd restarted
    /// (task 304). They are rebuilt on the new client when it returns.
    func switchToOffline(session: ChatSession) {
        feedSession = nil
        ideasSession = nil
        sideChatList = nil
        connection = .offline(session)
    }

    private func dropSessions() {
        activitySession = nil
        feedSession = nil
        ideasSession = nil
        schedulesSession = nil
        approvalsSession = nil
        sideChatList = nil
    }

    // MARK: - Inspector

    /// A waiting-notification click: the chat, with the Approvals panel open.
    /// With an approval id, from an activity row, the panel opens on that row.
    private func openApprovalsPanel(approvalID: String?) {
        highlightedApprovalID = approvalID
        selection = .chat
        inspectorPanel = .approvals
        showInspector = true
    }

    /// An activity row waiting on an approval: the Approvals panel, opened on it.
    func openApprovalFromActivity(_ id: String) {
        openApprovalsPanel(approvalID: id)
    }

    /// Shows or hides the inspector. Opening it while approvals wait shows
    /// them, since the toggle's badge is what invited the click.
    func toggleInspector() {
        if showInspector {
            showInspector = false
            return
        }
        if approvalNotifier.pendingCount > 0 {
            inspectorPanel = .approvals
        }
        showInspector = true
    }

}

#Preview {
    MacRootView(
        approvalNotifier: ApprovalNotifier(),
        quickAsk: PendingQuickAskStore(),
        engineConnectionGeneration: 0,
        reportCenter: MacReportCenter(),
        showInspector: .constant(false),
        inspectorPanel: .constant(.live)
    )
}
