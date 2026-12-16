import CoreSpotlight
import Foundation
import MaxKit
import SwiftUI

/// The Mac frame of `docs/mac-design.md`: the icon rail, then the column
/// the selected destination shows, with the floating pills over the chat.
///
/// The window has no toolbar and no title text: the rail is the
/// navigation, the pills float over the column, and the traffic lights
/// sit in the rail's top area over the background.
struct MacRootView: View {
    /// Internal, not private, because the detail columns live in
    /// `MacRootView+Columns.swift`; the sessions below are too.
    @State var selection: Destination? = .chat
    @State var connection: MacConnection = .starting
    /// Internal for `MacRootView+Connection.swift`, as are `sideChatList`,
    /// `reloadSideChats` and `dropSessions`.
    /// The reconnect machine both roots share: a connect request that
    /// arrives while one is in flight queues instead of dropping (M96).
    @State var reconnectMachine = ReconnectMachine<MacConnectRequest>()
    @State var activitySession: ActivitySession?
    @State var feedSession: FeedSession?
    @State var ideasSession: IdeasSession?
    @State var schedulesSession: SchedulesSession?
    @State var approvalsSession: ApprovalsSession?
    /// The needs-you list behind the rail entry and its sheet.
    @State var needsYou: MacNeedsYouModel?
    @State var isNeedsYouPresented = false
    /// The Soul and Memory sessions, kept at the root rather than in
    /// the inspector panel so a draft survives the panel closing and
    /// an offline spell; the reconnect adopts its client (task 728).
    @State var memoryDocuments: MemoryDocumentsSession?
    /// Scroll the approvals panel to this request, if any.
    @State var highlightedApprovalID: String?
    /// The live models kept through an offline spell while the live panel
    /// was open, so a short engine restart never closes it.
    @State var heldLive: MacLiveModels?
    /// The app's shared approval notifier.
    let approvalNotifier: ApprovalNotifier
    /// The app's status poller: the rail's Stop everything shares its
    /// typed outcome and its re-read (task 728, item 1).
    let statusPoller: MaxStatusPoller
    /// The app's shared finished-run notifier; the root keeps its
    /// visible chat current so a run about the open chat refreshes it
    /// instead of bannering (task 229).
    let runNotifier: RunNotifier
    /// Questions the quick-ask panel sent. The chat sends the waiting one
    /// as soon as it has a connected session.
    let quickAsk: PendingQuickAskStore
    let engineConnectionGeneration: Int
    /// The app's problem-report center: the root keeps its context
    /// current and flushes its outbox whenever Max is usable.
    let reportCenter: MacReportCenter
    /// Moves when the owner erases Max from Settings (`MacRootView+Erase.swift`).
    let ownerErase: OwnerEraseSignal
    /// Bumped as `afterOwnerErase()` starts; a connect that sees it move discards its chat.
    @State var eraseGeneration = 0
    @State var sideChatList: SideChatList?
    /// Whether New chat can start, for the rail in `MacRootView+Columns.swift`.
    var sideChatListAvailable: Bool { sideChatList != nil }
    @State var chatSearchText = ""
    /// Internal for `MacRootView+CommandPalette.swift`, as are the two
    /// palette states below it.
    @State var isChatsPanelShown = false
    /// The command palette (`⌘K`, the rail's search icon) and its own
    /// chat list, made fresh each time it opens so its query never
    /// narrows the chat list panel's rows. Nil while maxd is not
    /// running; the palette opens anyway and says so.
    @State var isCommandPaletteShown = false
    @State var commandPaletteList: SideChatList?
    @State private var isConfirmingStop = false
    /// The rail stop's outcome, shown until the owner dismisses it: a
    /// failed or unconfirmed stop must never read as a stop.
    @State var stopResultText: String?
    /// Offers the open chat or the current page to the iPhone.
    @State private var handoff = MacHandoff()
    /// Keeps Spotlight in step with the chats the side list loads.
    @State private var spotlightIndex = SpotlightChatIndex(sink: CoreSpotlightChatIndex())
    @Binding var showInspector: Bool
    /// Whether the settings card floats over this window; the app owns
    /// it so the app menu's `⌘,` and the rail icon agree.
    @Binding var showSettings: Bool
    /// The settings panes' dependencies, for the card.
    let settingsDependencies: MacSettingsDependencies
    /// Bumped by the menu bar's "Show live view": the segment choice
    /// is this window's own, so the menu bar asks instead of setting.
    let liveViewRequestCount: Int
    /// Where the inspector's "Expand" hands the streams for the separate
    /// live viewer window. Internal, not private, because the detail
    /// columns pass it to the inspector.
    let liveViewerState: LiveViewerWindowState
    /// The app's share drain (task 444): bound in
    /// `MacRootView+Connection.swift`, drained on activation and
    /// when a chat opens.
    let shareDrain: ShareDrainCoordinator
    /// Internal, not private, because the refused-share row in
    /// `MacRootView+Columns.swift` shows in the active window only.
    @Environment(\.scenePhase) var scenePhase
    @State private var seenLiveViewRequests = 0
    /// The inspector segment this window last showed, remembered per
    /// window (`docs/mac-design.md` step 4).
    @SceneStorage("macInspectorPanel") var storedInspectorPanel =
        InspectorPanel.activity.rawValue
    /// The inspector width this window last showed, remembered per
    /// window like the segment (task 797); the frame clamps it to the
    /// window it finds itself in.
    @SceneStorage("macInspectorWidth") var storedInspectorWidth =
        MacInspectorWidth.defaultWidth
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    var body: some View {
        GeometryReader { geometry in
            windowFrame(width: geometry.size.width)
        }
        .overlay { commandPaletteOverlay }
        .animation(
            reduceMotion ? nil : .easeOut(duration: 0.15), value: isCommandPaletteShown
        )
        .background(MaxTheme.ColorToken.background.color)
        .focusedSceneValue(\.maxNewChat, newChatCommand)
        .toolbar(removing: .title)
        .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
        // The toolbar shows no title, but the Window menu and Mission
        // Control still name the page.
        .navigationTitle(Text(verbatim: selection?.title ?? "Max"))
        .alert("Stop everything?", isPresented: $isConfirmingStop) {
            Button("Cancel", role: .cancel) {}
            Button("Stop", role: .destructive) { stopEverything() }
        } message: {
            MaxTheme.text("Every task in flight stops.", style: .caption)
        }
        .alert(
            "Stop everything",
            isPresented: Binding(
                get: { stopResultText != nil },
                set: { if !$0 { stopResultText = nil } }
            )
        ) {
            Button("OK", role: .cancel) { stopResultText = nil }
        } message: {
            MaxTheme.verbatim(stopResultText ?? "", style: .caption)
                .accessibilityIdentifier("stop-everything-result")
        }
        // The reconnect promotion lives on the stable root, not in the
        // chat column (task 728, item 2): disconnecting, moving to
        // Activity and recovering there still promotes the root.
        .onChange(of: connection.session?.connectionState) { _, state in
            guard let state else { return }
            handleConnectionState(state)
        }
        .onChange(of: connection.session?.isConnected) { _, connected in
            guard let connected else { return }
            if case .recoverOfflineChat = rootConnectionPromotion(
                isOffline: isOfflineConnection, isConnected: connected
            ) {
                Task { await connect(request: .connect(recoverOfflineChat: true, retry: false)) }
            }
        }
        .task(id: engineConnectionGeneration) {
            await connect()
        }
        .onDisappear { reconnectMachine.apply(.cancelPending) }
        .onChange(of: ownerErase.count) { _, _ in Task { await afterOwnerErase() } }
        .onAppear {
            Task { await reloadSideChats() }
            if approvalNotifier.consumeOpenRequest() {
                openApprovalsPanel(approvalID: approvalNotifier.consumeOpenApprovalID())
            }
            if approvalNotifier.consumeReconnectRequest() {
                Task { await connect() }
            }
            consumeLiveViewRequest()
            if let request = approvalNotifier.consumeRunOpenRequest() {
                openSideChat(request.conversationID, runID: request.runID)
            }
        }
        // A share kept while away sends on activation; a
        // current-chat share waits for a chat to open; a sent
        // share refreshes the open chat and the chat list.
        .onChange(of: scenePhase) { _, phase in
            if phase == .active {
                // The active window owns the drain: rebind to its
                // client and chat before draining.
                if case .ready(let session, _, _, _, let client) = connection {
                    shareDrain.bind(client: client, currentChat: { [weak session] in
                        session?.openConversationID
                    })
                }
                Task { await shareDrain.drain() }
            }
        }
        .onChange(of: connection.session?.openConversationID) { _, id in
            if id != nil { Task { await shareDrain.drain() } }
        }
        .onChange(of: shareDrain.sentRevision) { _, _ in
            connection.session?.refreshOpenChat()
            Task { await reloadSideChats() }
        }
        .onAppear(perform: updateRunNotifierVisibleChat)
        .onChange(of: visibleChatID) { _, _ in updateRunNotifierVisibleChat() }
        .modifier(MacScreenDiagnostics(selection: selection))
        .maxDeepLinkHandler(handleDeepLink)
        .modifier(MacReportHooks(
            center: reportCenter, connection: connection, selection: selection,
            visibleInspector: showInspector && showsInspectorToggle ? inspectorPanel : nil
        ))
        .onChange(of: approvalNotifier.openRequestCount) { _, _ in
            _ = approvalNotifier.consumeOpenRequest()
            openApprovalsPanel(approvalID: approvalNotifier.consumeOpenApprovalID())
        }
        .onChange(of: liveViewRequestCount) { _, _ in consumeLiveViewRequest() }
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
        // A tap on the 426 failure notice: re-run the connect and its
        // version check. What the check finds decides what shows; the
        // update screen is never forced from the notice.
        .onChange(of: approvalNotifier.reconnectRequestCount) { _, _ in
            _ = approvalNotifier.consumeReconnectRequest()
            Task { await connect() }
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
        .sheet(isPresented: $isNeedsYouPresented) {
            if let needsYou, let client = connection.client {
                MacNeedsYouSheet(model: needsYou, client: client)
            }
        }
        .onChange(of: connection.client.map { ObjectIdentifier($0) }) { _, client in
            guard client != nil else { return }
            Task { await loadNeedsYouIfNeeded() }
        }
    }

    /// The chat on screen, for finished-run presentation (task 229):
    /// the open conversation while the chat destination shows it. The
    /// notifier itself checks the main window is key.
    private var visibleChatID: String? {
        selection == .chat ? connection.session?.openConversationID : nil
    }

    private func updateRunNotifierVisibleChat() {
        runNotifier.visibleConversationID = visibleChatID
        let session = connection.session
        runNotifier.onRefreshOpenChat = { session?.refreshOpenChat() }
    }

    /// The "Chats" pill and the panel it opens, anchored under it.
    var chatsPill: some View {
        MacChatsPill { isChatsPanelShown.toggle() }
            .popover(isPresented: $isChatsPanelShown, arrowEdge: .bottom) {
                if let sideChatList {
                    MacChatListPanel(
                        list: sideChatList,
                        searchText: $chatSearchText,
                        selectedChatID: selectedChatID,
                        onOpen: { id in
                            isChatsPanelShown = false
                            openSideChat(id)
                        },
                        onRename: renameSideChat,
                        onDelete: deleteSideChat,
                        onNewChat: {
                            isChatsPanelShown = false
                            startNewChat()
                        }
                    )
                }
            }
    }

    /// The connection state the rail dot and the status pill carry.
    var railConnectionState: MacConnectionState {
        switch connection {
        case .ready: return .connected
        case .starting, .offline: return .reconnecting
        case .needsUpdate, .unavailable: return .notRunning
        }
    }

    /// Stop everything from the rail menu, nil while maxd is unreachable.
    var stopEverythingAction: (() -> Void)? {
        guard case .ready = connection else { return nil }
        return { isConfirmingStop = true }
    }

    /// The open chat while Chat shows; nil on every other destination.
    private var selectedChatID: String? {
        guard selection == .chat else { return nil }
        return connection.session?.openConversationID
    }

    /// Reloads the side chats without changing the search.
    func reloadSideChats() async {
        await sideChatList?.load(openConversationID: nil, query: chatSearchText)
        await indexChatsForSpotlight()
    }

    /// Makes Spotlight hold exactly the chats the side list holds. A
    /// search narrows the list to its matches, and the list is not there
    /// before the first connect; neither is indexed.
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

    /// Starts a new chat for a fixed starter, leaving its prompt unsent in
    /// the composer. The existing insertion path keeps any typed draft.
    func composeInNewChat(_ text: String) {
        selection = .chat
        connection.session?.startNewConversation()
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

    private var newChatCommand: MacNewChatCommand {
        MacNewChatCommand(isEnabled: canUseNewChatCommand) {
            guard canUseNewChatCommand else { return }
            startNewChat()
        }
    }

    private var canUseNewChatCommand: Bool {
        guard case .ready = connection else { return false }
        return sideChatListAvailable
    }

    /// Starts a new chat in the Chat destination and refreshes the list, so
    /// the chat it replaced shows up there once it has a message. The rail
    /// and the chat list panel share this action with File → New chat.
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
    /// newest remaining chat or a new one, and the list reloads. The
    /// session knows the delete is this device's own before it starts,
    /// so a 404 meanwhile never says another device deleted it.
    private func deleteSideChat(id: String) {
        connection.session?.deletionStarted(id: id)
        Task {
            guard let outcome = await sideChatList?.delete(id: id) else {
                connection.session?.deletionFailed(id: id)
                return
            }
            // The session decides what the outcome leaves: see
            // `deletionEnded(id:outcome:)`.
            let left = await connection.session?.deletionEnded(id: id, outcome: outcome) ?? false
            if left {
                await reloadSideChats()
            }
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
        shareDrain.unbind()
        heldLive = liveModelsToHold()
        feedSession = nil
        ideasSession = nil
        sideChatList = nil
        closeCommandPalette()
        connection = .offline(session)
    }

    func dropSessions() {
        activitySession = nil
        feedSession = nil
        ideasSession = nil
        schedulesSession = nil
        approvalsSession = nil
        memoryDocuments = nil
        sideChatList = nil
        // The palette's rows are the old connection's chats; after an
        // erase they are chats that no longer exist.
        closeCommandPalette()
    }

    // MARK: - Inspector

    /// The menu bar asked for the live view: the chat, with the Live
    /// segment showing. A request that arrived before this window
    /// existed is answered on appear, once.
    private func consumeLiveViewRequest() {
        guard liveViewRequestCount != seenLiveViewRequests else { return }
        seenLiveViewRequests = liveViewRequestCount
        selection = .chat
        inspectorPanel = .live
        showInspector = true
    }

}

#Preview {
    MacRootView(
        approvalNotifier: ApprovalNotifier(),
        statusPoller: MaxStatusPoller(
            approvals: ApprovalNotifier(), finishedRuns: RunNotifier()
        ),
        runNotifier: RunNotifier(),
        quickAsk: PendingQuickAskStore(),
        engineConnectionGeneration: 0,
        reportCenter: MacReportCenter(),
        ownerErase: OwnerEraseSignal(),
        showInspector: .constant(false),
        showSettings: .constant(false),
        settingsDependencies: MacSettingsDependencies(
            onboarding: OnboardingSession(), agent: AgentRegistration(defaults: .standard),
            loginItem: LoginItemRegistration(defaults: .standard),
            engineInstall: EngineInstallSession(), reportCenter: MacReportCenter(),
            quickAsk: QuickAskController(
                store: QuickAskShortcutStore(), pending: PendingQuickAskStore()
            ),
            ownerErase: OwnerEraseSignal(), shareDrain: ShareDrainCoordinator(inbox: nil)
        ),
        liveViewRequestCount: 0,
        liveViewerState: LiveViewerWindowState(),
        shareDrain: ShareDrainCoordinator(inbox: nil)
    )
}
