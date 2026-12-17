import Combine
import os
import SwiftUI
#if canImport(UIKit)
    import UIKit
#endif

/// The chat column: the transcript, the run's failure if any, and the composer.
///
/// The transcript scrolls under the top chrome and under the composer: the composer sits in a
/// bottom safe-area bar with no background of its own, and the platform soft edge fades rows
/// at both ends instead of cutting them off under the chrome or the composer. A safe-area bar,
/// not an inset: only a bar makes the scroll view draw its edge effect under it.
///
/// A reply that never arrived leaves its caption under the owner's message, where the
/// reply would have been, so an old failure stays with its message as the chat goes on.
public struct ChatScreen: View {
    // Internal, not private: the scroll callbacks in
    // `ChatScreenScroll.swift` read the session too, and the run a
    // feed row or a push asked to scroll to.
    @Bindable var session: ChatSession
    // Internal, not private: the composer area in
    // `ChatScreen+Composer.swift` reads the calendar too.
    @Environment(\.calendar) var calendar
    // Internal, not private: the composer area in
    // `ChatScreen+Composer.swift` reads the locale too.
    @Environment(\.locale) var locale
    // Internal: the dictation notice in `ChatScreen+Composer.swift`
    // opens the microphone settings through it (task 870).
    @Environment(\.openURL) var openURL
    /// The open drawer hides the composer and the jump-to-end circle; they keep
    /// their place so the transcript never moves.
    @Environment(\.maxIsBehindDrawer) var isBehindDrawer
    /// The inspector's Live segment shows the stream instead of the
    /// card while it is open (decision 3319).
    @Environment(\.maxLiveViewShownElsewhere) var liveViewShownElsewhere
    // The scroll state is internal, not private: the callbacks that write
    // it live in `ChatScreenScroll.swift`.
    /// What the scroll callbacks remember: where the owner reads, the
    /// phase, the drag and the transcript's own glide. Never observed, so
    /// writing it from a callback never re-runs the body.
    @State var tracker = ChatScrollTracker()
    /// The jump circle, copied from the tracker only when it flips.
    @State var showsJumpToEnd = false
    /// The bottom while the owner reads there, the top row when they
    /// scrolled up. The layout reads it, so it changes only at rest and
    /// on a tap or an opened chat, never from the geometry callback.
    @State var sizeChangeAnchor: ChatScrollSizeChangeAnchor = .bottom
    @Environment(\.accessibilityReduceMotion) var reduceMotion
    /// Reply bubbles that already popped in, so scrolling never replays one.
    @State private var poppedReplyIDs: Set<UUID> = []
    /// The completion seen when this screen opened the chat
    /// (task 922); the reply that may pop derives from it in the
    /// render that inserts the row, so eligibility and insertion
    /// are one state change, not an `onChange` after mounting.
    @State private var arrivalBaseline: BubbleArrivalBaseline
    /// Live replies whose bubble has been on screen, so the
    /// appearance window only retires completions nobody saw.
    @State private var appearedReplyIDs: Set<UUID> = []
    /// The transcript's size, for the one-screen reply budget. Written
    /// only when it changes; the budget buckets it, so a resize that does
    /// not move the budget re-renders nothing.
    @State private var transcriptSize: CGSize = .zero
    /// The reply part that just showed during a live arrival; the
    /// transcript scrolls its top to the top of the visible area.
    @State private var revealedPart: ChatReplyPartID?
    /// The running `chat-open` interval: from a conversation's selection
    /// until its first page is on screen.
    @State private var chatOpenInterval: (state: OSSignpostIntervalState, startedAt: Date)?
    private static let chatOpenSignposter = OSSignposter(
        logger: Logger(subsystem: "dev.senoldogan.max", category: "ChatOpen"))
    /// One body line at the owner's text size, for the reply budget.
    @ScaledMetric(relativeTo: .body) private var bodyLineHeight: CGFloat = 22
    /// The full live viewer, on the same shared models as the live card.
    // Internal, not private: the sheet is presented from
    // `ChatScreen+Composer.swift`, and the mini player in
    // `ChatScreen+Live.swift` reads it.
    @State var showingLiveViewer = false
    /// Which stream the viewer opens on: the picture the run offers.
    @State var liveViewerChoice: LiveStreamChoice = .browser
    /// The composer area's top edge in global coordinates, reported by
    /// `composerArea`, so the mini player floats above it.
    @State var composerTopY: CGFloat = .infinity
    /// Where this column draws the large mascot, or nil while another
    /// place shows it. The iPhone passes `.emptyChat` (its chrome holds
    /// the header avatar); the Mac passes `chatMascotPlacement(...)`, so
    /// the mascot sits in the inspector header, the middle of an empty
    /// chat, or the column's top centre, one place at a time (task 795).
    private let mascotPlacement: ChatMascotPlacement?
    /// The schedule opened from a home chat's chip (task 860).
    @State private var scheduleEditor: ChatScheduleEditor?
    /// Whether the composer's field holds the keyboard focus. The Mac number
    /// keys answer a question only while it does not, so typing is never
    /// swallowed by a tap target.
    // Internal, not private: the composer in
    // `ChatScreen+Composer.swift` binds the focus.
    @FocusState var composerFocused: Bool
    public init(session: ChatSession, mascotPlacement: ChatMascotPlacement?) {
        self.session = session
        self.mascotPlacement = mascotPlacement
        _arrivalBaseline = State(
            initialValue: BubbleArrivalBaseline(
                conversationID: session.openConversationID,
                completedReplyID: session.transcript.completedReplyID))
    }

    /// The reply that completed while this screen was watching, the
    /// only one that may pop (tasks 907, 922): a completion already
    /// in the transcript when the chat opened is history. Nil
    /// between runs.
    private var liveReplyID: UUID? {
        BubbleArrival.liveReplyID(
            completedReplyID: session.transcript.completedReplyID,
            baseline: arrivalBaseline,
            openConversationID: session.openConversationID)
    }

    /// Loads the schedule whose home chat is open and shows its editor.
    private func openSchedule() {
        guard let conversationID = session.openConversationID else { return }
        Task {
            let schedules = SchedulesSession(client: session.client)
            await schedules.load()
            guard let schedule = schedules.schedules.first(where: { $0.conversationID == conversationID })
            else { return }
            scheduleEditor = ChatScheduleEditor(session: schedules, schedule: schedule)
        }
    }

    public var body: some View {
        transcript
            .overlay {
                liveMiniPlayerOverlay
                    .opacity(isBehindDrawer ? 0 : 1)
                    .accessibilityHidden(isBehindDrawer)
                    .allowsHitTesting(!isBehindDrawer)
            }
            // The reply focus layer (task 926) over this column alone, so
            // the Mac rail and inspector stay sharp; Reduce Motion crossfades.
            .overlay {
                if let target = session.visibleReplyTarget, session.isReplyFocusPresented,
                    !isBehindDrawer
                {
                    ReplyFocusLayer(session: session, target: target, composerTopY: composerTopY)
                        .transition(reduceMotion ? .opacity
                            : .opacity.combined(with: .scale(scale: 0.98, anchor: .bottom)))
                }
            }
            .animation(reduceMotion ? .easeOut(duration: 0.15) : .spring(duration: 0.34),
                       value: session.isReplyFocusPresented)
            // The chrome's watch button asks for the full viewer; the
            // screen that owns the sheet answers.
            .onChange(of: session.liveViewerRequests) { _, _ in openLiveViewer() }
            .background(MaxTheme.ColorToken.background.color)
            // Cards open their detail, links the in-app browser (task 642).
            .chatProductCards(session: session)
            #if canImport(UIKit)
                // Picture bytes are the chat's largest memory; the system
                // asking for memory back drops them (task 623).
                .onReceive(
                    NotificationCenter.default.publisher(
                        for: UIApplication.didReceiveMemoryWarningNotification
                    )
                ) { _ in session.clearPictureCache() }
            #endif
            // The notice travels with the alert, so its sentence stays on
            // screen while the alert closes.
            .alert(
                Text(localized("Chat deleted", table: "Chat")),
                isPresented: noticeBinding,
                presenting: session.notice
            ) { _ in
                Button(String(localized: "OK", table: "Chat", bundle: .module)) { session.dismissNotice() }
            } message: { notice in
                Text(verbatim: notice.text)
            }
            .sheet(item: $scheduleEditor) { target in
                ScheduleEditorSheet(session: target.session, schedule: target.schedule, onOpenChat: nil)
            }
    }


    /// The rows, then the items under them in the order `chatScrollTarget` reads them.
    private var timelineStack: some View {
        let separators = chatTimeSeparators(session.transcript.messages, calendar: calendar)
        return LazyVStack(spacing: 12) {
            ForEach(chatTimelineRows(session.transcript)) { row in
                timelineRow(row, separators: separators)
                    .id(row.id)
            }
            if showsChatTypingRow(session.transcript) {
                typingIndicator
                    .id(ChatTimelineRow.ID.typingIndicator)
            }
            if let failure = session.transcript.failure {
                failureLine(failure, alignment: .leading)
                    .id(ChatTimelineRow.ID.runFailure)
            }
            liveCard
        }
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                transcriptContent
            }
            .accessibilityIdentifier("chat-transcript-scroll")
            .overlay {
                if session.showsEmptyChat {
                    ChatEmptyState(
                        isLoading: session.isLoading,
                        mascotSession: mascotPlacement == .emptyChat ? session : nil
                    )
                }
            }
            // Inside the composer bar's safe area, so it floats just above the
            // composer (and the keyboard), centered.
            .overlay(alignment: .bottom) {
                ZStack {
                    if showsJumpToEnd {
                        ChatJumpToEndButton { jumpToEnd(proxy) }
                            .padding(.bottom, 8)
                            .transition(.opacity)
                            // Hidden on its own, not only with the screen behind
                            // the drawer: a circle that was just used stayed in
                            // the tree under a hidden container (task 483).
                            .accessibilityHidden(
                                DrawerCoveredControl.jumpToEnd.isCovered(
                                    drawerOpen: isBehindDrawer
                                )
                            )
                    }
                }
                // Only the circle fades; the transcript itself never animates.
                .animation(.easeOut(duration: 0.2), value: showsJumpToEnd)
                .opacity(isBehindDrawer ? 0 : 1)
                .allowsHitTesting(!isBehindDrawer)
            }
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(sizeChangeAnchor.unitPoint, for: .sizeChanges)
            .onScrollGeometryChange(for: ChatScrollMetrics.self, of: ChatScrollMetrics.init) { old, new in
                followGeometry(from: old, to: new, proxy: proxy)
            }
            .onGeometryChange(for: CGSize.self, of: { $0.size }) { _, size in
                if transcriptSize != size { transcriptSize = size }
            }
            .onChange(of: revealedPart) { _, part in
                if let part { scrollToRevealedPart(part, proxy: proxy) }
            }
            // A live completion nobody sees within the window — the
            // owner reading scrolled up — becomes history, so
            // scrolling down to it later never pops or replays the
            // part reveal.
            .task(id: liveReplyID) {
                guard let id = liveReplyID else { return }
                try? await Task.sleep(
                    for: .milliseconds(BubbleArrival.appearanceWindowMilliseconds))
                guard !Task.isCancelled, !appearedReplyIDs.contains(id) else { return }
                poppedReplyIDs.insert(id)
            }
            .onScrollPhaseChange { _, phase, context in
                scrollPhaseChanged(to: phase, metrics: ChatScrollMetrics(context.geometry), proxy: proxy)
            }
            // Opening a chat, switching to another one or coming back to it
            // lands at its end, cached or fresh, short or long.
            .onAppear { land(proxy) }
            .onChange(of: session.isLoading, initial: true) { _, loading in
                if loading {
                    if let old = chatOpenInterval {
                        Self.chatOpenSignposter.endInterval("chat-open", old.state)
                    }
                    let id = Self.chatOpenSignposter.makeSignpostID()
                    chatOpenInterval = (
                        Self.chatOpenSignposter.beginInterval("chat-open", id: id), .now
                    )
                } else if let interval = chatOpenInterval {
                    Self.chatOpenSignposter.endInterval("chat-open", interval.state)
                    chatOpenInterval = nil
                    let at = Date.now
                    let ms = max(0, at.timeIntervalSince(interval.startedAt) * 1000)
                    let count = max(0, session.transcript.messages.count)
                    Task {
                        await DiagnosticsLog.shared.record(
                            .timing(at: at, name: .chatOpen, milliseconds: ms, messageCount: count))
                    }
                }
            }
            .onChange(of: session.openConversationID) {
                // A different chat's completions are history until
                // one completes while this screen watches it.
                arrivalBaseline = BubbleArrivalBaseline(
                    conversationID: session.openConversationID,
                    completedReplyID: session.transcript.completedReplyID)
                land(proxy)
            }
            // A feed row, a push or a library item opened this chat
            // with a scroll ask: carry it out even when this chat
            // was already on screen (tasks 567, 951).
            .onChange(of: session.scrollRequestCount) { applyScrollIntent(proxy) }
            // On iOS the keyboard covers the tab bar; dragging the transcript hides it.
            .scrollDismissesKeyboard(.immediately)
            // The Mac's 1 to 4 answer the newest waiting question, but only
            // while the composer does not hold the keyboard focus.
            .onKeyPress { press in answerWithDigit(press) }
            // Command-R replies to the most recent replyable message
            // (task 275), as Reply in Mail does; there is no message
            // selection to name one. Disabled when there is none, so
            // the key is never swallowed for nothing, and while the
            // live viewer or the drawer covers the chat; the in-app
            // browser sheet is its own window and keeps its reload.
            .background {
                #if os(macOS)
                    Button("") { session.beginReplyToLatestMessage() }
                        .keyboardShortcut("r", modifiers: .command)
                        .disabled(
                            !session.canReplyToLatestMessage || showingLiveViewer
                                || isBehindDrawer
                        )
                        .opacity(0)
                        .accessibilityLabel(Text(localized("Reply", table: "Push")))
                        .accessibilityIdentifier("chat-reply-shortcut")
                #endif
            }
            // The transcript scrolls under the top chrome and under the composer; the
            // platform soft edge fades rows at both ends instead of cutting them off.
            .scrollEdgeEffectStyle(.soft, for: [.top, .bottom])
            #if os(macOS)
                // The Mac's floating pills overlay the column with no
                // bar of their own, so the first row rested under them
                // and the soft top edge had nothing to draw under
                // (task 682). A clear top bar the pills' height (12 pt
                // padding, 36 pt pill) reserves the inset and lets the
                // fade draw. iOS already has its chrome bar. With the
                // inspector closed, a chat with messages shows the mascot
                // on the pills' centre line, the iPhone header's place
                // (task 795); open, the mascot is in the inspector
                // header and the bar keeps only the pills' height
                // (task 897).
                .modifier(ChatMacTopBar(session: session, placement: mascotPlacement))
            #endif
            .safeAreaBar(edge: .bottom, spacing: 0) {
                composerArea
                    .opacity(isBehindDrawer ? 0 : 1)
                    .accessibilityHidden(
                        DrawerCoveredControl.composer.isCovered(drawerOpen: isBehindDrawer)
                    )
            }
            // A bubble popping in, the dots starting, the card showing or an approval
            // appearing all scroll to the content's end, so a bubble that pops in above
            // the live card never pushes the card off screen. Not while text is collected.
            .onChange(of: chatScrollTail(session.transcript)) { old, new in
                followTail(from: old, to: new, proxy: proxy)
            }
            // A tap on the waiting caption brings the pending card back
            // into view (decision 3317).
            .onChange(of: session.pendingCardScrollRequests) { scrollToPendingCard(proxy) }
        }
    }

    /// The scrolled content: the rows in the reading column, then the end
    /// marker every scroll to the bottom aims at.
    ///
    /// A short chat sits at the bottom, next to the composer: a clear frame
    /// one viewport tall stands behind the rows, so the content is at least
    /// that tall and the rows sit at its bottom. Its height comes from the
    /// scroll view in the same layout pass, never from state the geometry
    /// callback writes, so no measured height feeds back into the layout it
    /// was measured from. This is layout, not the scroll anchor's alignment
    /// role: on macOS that role draws the rows at the bottom while clicks
    /// still land where they would sit at the top.
    private static var transcriptTopInset: CGFloat {
        #if os(macOS)
            MaxTheme.Spacing.macTranscriptTopInset
        #else
            MaxTheme.Spacing.screenMargin
        #endif
    }

    private var transcriptContent: some View {
        ZStack(alignment: .bottom) {
            Color.clear
                .containerRelativeFrame(.vertical)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            VStack(spacing: 0) {
                timelineStack
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.bottom, MaxTheme.Spacing.screenMargin)
                    // On the Mac the floating pills occupy the top 48 pt;
                    // the first row starts below them (task 669). The
                    // iPhone chrome already reserves its own safe area.
                    .padding(.top, Self.transcriptTopInset)
                    .readableColumn()
                ChatTranscriptEndMarker()
            }
        }
    }

    @ViewBuilder
    private func timelineRow(
        _ row: ChatTimelineRow, separators: [UUID: ChatTimeSeparator]
    ) -> some View {
        switch row {
        case .message(let message):
            messageRow(message, separator: separators[message.id])
        case .recoveryStep(let step):
            ChatRecoveryRow(step: step, locale: locale)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .refusedStep(let step):
            ChatRefusedStepRow(step: step)
        case .approval(let approval):
            pendingCardTracked(
                ApprovalCard(approval: approval) { decision in
                    Task {
                        await session.decideApproval(
                            id: approval.id, allow: decision.allow, scope: decision.scope,
                            alwaysAllowSite: decision.alwaysAllowSite
                        )
                    }
                },
                card: approval.status == .pending ? .approval(approval.id) : nil
            )
        case .secret(let request):
            pendingCardTracked(
                SecretRequestCard(
                    request: request,
                    onSave: { value in
                        Task { await session.saveSecret(id: request.id, value: value) }
                    },
                    onCancel: {
                        Task { await session.cancelSecret(id: request.id) }
                    }
                ),
                card: request.status == .pending ? .secret(request.id) : nil
            )
        case .help(let request):
            pendingCardTracked(
                OwnerHelpCard(request: request) { openLiveViewer() },
                card: request.status == .pending ? .help(request.id) : nil
            )
        }
    }

    /// A pending card reports whether it is on screen, so the waiting
    /// caption shows only while the card is scrolled out of view
    /// (decision 3317: one place per thing). Half the card in the
    /// viewport counts as on screen. A resolved card reports nothing:
    /// it no longer waits on anybody. Leaving the lazy stack also
    /// reports not visible, for a card scrolled far away between two
    /// visibility callbacks.
    @ViewBuilder
    private func pendingCardTracked<Content: View>(
        _ content: Content, card: PendingChatCard?
    ) -> some View {
        if let card {
            content
                .onScrollVisibilityChange(threshold: 0.5) { visible in
                    session.pendingCardVisibilityChanged(card, visible: visible)
                }
                .onDisappear { session.pendingCardVisibilityChanged(card, visible: false) }
        } else {
            content
        }
    }

    /// Whether the message is a reply the owner can copy, share or hear.
    /// Internal: the hover actions in `ChatScreen+HoverActions.swift` read it too.
    func offersReplyActions(_ message: ChatMessage) -> Bool {
        !message.role.isOwner && !message.text.isEmpty
    }

    /// The bubble with its menu and VoiceOver actions; the swipe is
    /// on the bubble itself. A swipe is never the only way in: the
    /// same Reply is in the menu, on Mac hover and as a custom action.
    @ViewBuilder
    private func messageBubble(_ message: ChatMessage) -> some View {
        let bubble = MessageBubble(
            message,
            cardImages: session.cardImages,
            attachments: session.attachmentLoader,
            popsIn: popsIn(message),
            partBudget: replyPartBudget,
            numberedQuestionID: numberedQuestionID(for: message),
            // Behind the `attachments` version feature: before the
            // check answers, and on an engine without it, a picture
            // is its placeholder and no bytes are requested.
            pictureLoader: session.pictureLoader,
            onChooseQuestion: { question, option in answer(message, question, option) },
            canActOnDrafts: session.engineInfo?.supports(.messageDrafts) == true
                && session.isConnected && !session.isReadOnly,
            onMessageDraftAction: { card, action in
                try await session.performMessageDraft(card, action: action)
            },
            onPopped: {
                // Mark it after the pop, so the mark cannot cut it short.
                Task {
                    try? await Task.sleep(
                        for: .milliseconds(BubbleArrival.markDelayMilliseconds))
                    poppedReplyIDs.insert(message.id)
                }
            },
            onPartRevealed: { index in
                revealedPart = ChatReplyPartID(messageID: message.id, index: index)
            },
            onArrivalAppeared: { appearedReplyIDs.insert(message.id) },
            hoverActions: hoverActions(for: message),
            onSwipeReply: session.canReply(to: message)
                ? { session.beginReply(to: message) } : nil,
            onGoToOriginal: { id in goToOriginal(id) }
        )
        .equatable()
        let canReply = session.canReply(to: message)
        let originalID = message.replyQuote.flatMap { $0.deleted ? nil : $0.targetID }
        bubble
            .modifier(MessageMenu(
                shown: canReply || originalID != nil || session.canRevise(message)
                    || offersReplyActions(message)
            ) { messageMenu(message) })
            .accessibilityActions {
                if canReply {
                    Button(String(localized: "Reply", table: "Push", bundle: .module)) {
                        session.beginReply(to: message)
                    }
                }
                if let originalID {
                    Button(String(localized: "Go to original", table: "Chat", bundle: .module)) {
                        goToOriginal(originalID)
                    }
                }
            }
    }

    /// What the owner can do with one message. Internal: the hover
    /// `ellipsis` menu shows these same items.
    @ViewBuilder
    func messageMenu(_ message: ChatMessage) -> some View {
        if session.canReply(to: message) {
            Button { session.beginReply(to: message) } label: {
                Label {
                    Text(localized("Reply", table: "Push"))
                } icon: {
                    MaxIcon.reply.image
                }
            }
            #if os(macOS)
                // Shown so the menu teaches the shortcut; in the chat
                // itself Command-R replies to the latest message.
                .keyboardShortcut("r", modifiers: .command)
            #endif
            .accessibilityIdentifier("chat-message-reply")
        }
        if let originalID = message.replyQuote.flatMap({ $0.deleted ? nil : $0.targetID }) {
            Button { goToOriginal(originalID) } label: {
                Text(localized("Go to original", table: "Chat"))
            }
            .accessibilityIdentifier("chat-message-go-to-original")
        }
        if offersReplyActions(message) {
            Button { copyToClipboard(MarkdownRenderCache.spokenText(for: message.text)) } label: { Text(localized("Copy text", table: "Chat")) }
            Button { copyToClipboard(message.text) } label: { Text(localized("Copy Markdown", table: "Chat")) }
            ShareLink(item: message.text) { Text(localized("Share", table: "Chat")) }
            if session.isSpeakingReply {
                Button { toggleReadAloud(message) } label: { Text(localized("Stop speaking", table: "Chat")) }
            } else {
                Button { toggleReadAloud(message) } label: { Text(localized("Read Aloud", table: "Chat")) }
            }
        }
        if session.canRevise(message) {
            if message.role.isOwner {
                Button {
                    session.beginEditingMessage(message.id)
                } label: {
                    Text(localized("Edit", table: "Shared"))
                }
                // The message's text goes into the composer, so it waits for an
                // empty one: a half-typed message is never thrown away.
                .disabled(!session.canMoveToComposer)
            }
            Button {
                Task { await session.askAgain(messageID: message.id) }
            } label: {
                Text(localized("Ask again", table: "Chat"))
            }
        }
    }

    /// Scrolls to a reply's original through the same ask a feed row
    /// or a push makes; a target no longer in the transcript simply
    /// does not move.
    func goToOriginal(_ id: UUID) {
        session.scrollIntent = .message(id)
        session.scrollRequestCount += 1
    }

    /// One message with what hangs under it: its time separator above, and
    /// the waiting caption, the failure and the review button below, on the
    /// message's own side.
    private func messageRow(_ message: ChatMessage, separator: ChatTimeSeparator?) -> some View {
        // Behind `schedule_home_chat`: an engine that lists its
        // features without it keeps today's owner bubble. Before a
        // version check answers (saved history offline) the kind
        // itself is the proof: an older engine never sent one.
        let isEvent = message.isScheduledEvent && session.engineHasScheduleHomeChat != false
        return VStack(spacing: 8) {
            if let separator {
                ChatDateSeparator(separator.label(calendar: calendar, locale: locale, now: .now))
                    .padding(.bottom, 4)
            }
            if isEvent {
                ScheduledEventLine(
                    prompt: message.text, date: message.date,
                    calendar: calendar, locale: locale, now: .now,
                    onOpenSchedule: openSchedule
                )
            } else {
                messageBubble(message)
            }
            queuedCaptionLine(for: message)
            if session.supportsSkills, session.isConnected, !session.isReadOnly,
               let proposalID = message.skillProposalID {
                skillProposalCard(proposalID)
            }
            if let failure = message.failure {
                failureLine(failure, alignment: message.role.isOwner ? .trailing : .leading)
            }
            if session.canResume(message) {
                // The cut-off run's way onward, under its failure on the
                // owner's side. The capsule is the shared state action:
                // 44 pt, the label at the owner's text size, a spinner
                // while the call is in flight so a double tap cannot
                // send a second resume (task 346).
                MaxStateButton(
                    action: MaxStateAction(
                        title: localized("Resume", table: "Chat"),
                        isRunning: session.resumingMessageID == message.id,
                        perform: { Task { await session.resumeRun(messageID: message.id) } }
                    )
                )
                .accessibilityIdentifier("chat-message-resume")
                .frame(maxWidth: .infinity, alignment: .trailing)
            }
            if message.notificationReplyFailed {
                // Recoverable failed reply (task 930): Resume's capsule
                // style, Try again and Dismiss under "Not sent".
                HStack(spacing: 8) {
                    MaxStateButton(action: MaxStateAction(
                        title: localized("Try again", table: "Shared"),
                        isRunning: session.retryingNotificationReplyIDs.contains(message.id),
                        perform: { Task { await session.retryNotificationReply(message.id) } }))
                    .accessibilityIdentifier("chat-notification-reply-retry")
                    MaxStateButton(action: MaxStateAction(
                        title: localized("Dismiss", table: "ShareMessages"), isRunning: false,
                        perform: { session.dismissNotificationReply(message.id) }))
                    .accessibilityIdentifier("chat-notification-reply-dismiss")
                }
                .frame(maxWidth: .infinity, alignment: .trailing)
            }
            if message.needsSendReview {
                MaxStateButton(
                    action: MaxStateAction(
                        title: localized("Review draft", table: "Chat"), isRunning: false,
                        perform: { session.reviewPendingMessage(message.id) }
                    )
                )
                .disabled(session.isReadOnly || !session.draft.isEmpty)
                .frame(maxWidth: .infinity, alignment: .trailing)
            }
        }
    }

    /// The reply menu's speak item: read this reply aloud, or stop what
    /// is being read. The language is the dictation language, the same
    /// one a spoken send's reply is read in.
    private func toggleReadAloud(_ message: ChatMessage) {
        if session.isSpeakingReply {
            session.stopSpeaking()
        } else {
            session.readAloud(
                message,
                language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
            )
        }
    }

    /// "Waiting in line" under a message the engine holds behind a reply,
    /// "Waiting to send" under one written offline that maxd has not seen.
    @ViewBuilder
    private func queuedCaptionLine(for message: ChatMessage) -> some View {
        switch queuedCaption(
            runState: message.runState, runID: message.runID, isOffline: session.isReadOnly
        ) {
        case .waitingInLine:
            MaxTheme.text(localized("Waiting in line", table: "Chat"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .trailing)
                .accessibilityIdentifier("chat-message-queued")
        case .waitingToSend:
            MaxTheme.text(localized("Waiting to send", table: "Chat"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .trailing)
                .accessibilityIdentifier("chat-message-waiting-to-send")
        case nil:
            EmptyView()
        }
    }

    private func skillProposalCard(_ proposalID: String) -> some View {
        let selection = session.selectionGeneration
        let scope = session.skillScope
        return SkillProposalCard(
            proposalID: proposalID,
            load: { id in
                guard canReviewSkill(selection: selection, scope: scope) else { throw CancellationError() }
                let proposal = try await session.client.skillProposal(id: id)
                try Task.checkCancellation()
                guard canReviewSkill(selection: selection, scope: scope) else { throw CancellationError() }
                return proposal
            },
            decide: { id, digest, decision in
                guard canReviewSkill(selection: selection, scope: scope) else { throw CancellationError() }
                let outcome = try await session.client.decideSkillProposal(
                    id: id, digest: digest, decision: decision
                )
                if outcome.status == "approved", canReviewSkill(selection: selection, scope: scope) {
                    session.invalidateSkillCatalog()
                }
                return outcome
            }
        )
        .id(proposalID)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func canReviewSkill(selection: UInt64, scope: UUID) -> Bool {
        session.selectionGeneration == selection && session.skillScope == scope && session.supportsSkills
            && session.isConnected && !session.isReadOnly && !session.isDiscarded
    }

    /// The question the Mac number keys answer: the newest one still waiting.
    /// An older card in the history never takes a keystroke.
    private var newestQuestion: (message: ChatMessage, question: AskQuestion)? {
        for message in session.transcript.messages.reversed() {
            if let question = message.questions.last(where: { !$0.isAnswered }) {
                return (message, question)
            }
        }
        return nil
    }

    /// The one question in `message` that draws its numbers, if any.
    private func numberedQuestionID(for message: ChatMessage) -> String? {
        guard let newest = newestQuestion, newest.message.id == message.id else { return nil }
        return newest.question.id
    }

    /// A tap on an option, or a number key: the label goes out as its own
    /// message replying to the message that asked (task 720), never
    /// through the composer, so a draft or an edit in progress is safe.
    private func answer(
        _ message: ChatMessage, _ question: AskQuestion, _ option: QuestionOption
    ) {
        guard !session.isReadOnly, !question.isAnswered else { return }
        Task { await session.answerQuestion(question, option: option, in: message) }
    }

    /// A digit answers the newest waiting question; anything else is ignored,
    /// and a focused composer keeps its keys.
    private func answerWithDigit(_ press: KeyPress) -> KeyPress.Result {
        guard !composerFocused, !session.isReadOnly, let newest = newestQuestion,
            let digit = press.characters.first, "1234".contains(digit),
            let option = newest.question.options.first(where: { $0.id == String(digit) })
        else { return .ignored }
        answer(newest.message, newest.question, option)
        return .handled
    }

    /// Characters of reply text that fit one screen of the chat area:
    /// the transcript's height minus the top chrome and the composer,
    /// the assistant text width (the column minus its margins, no
    /// bubble padding since task 682), the line height and glyph width.
    /// Bucketed to 50 so a small resize does not re-split every reply.
    /// Before the first measurement, the platform's rough screen.
    private var replyPartBudget: Int {
        guard transcriptSize.width > 0, transcriptSize.height > 0 else {
            #if os(macOS)
                return 1200
            #else
                return 600
            #endif
        }
        #if os(macOS)
            let columnWidth = min(transcriptSize.width, MaxReadableColumn.width)
        #else
            let columnWidth = transcriptSize.width
        #endif
        let bubbleTextWidth = columnWidth - 32
        let budget = ReplyBubbleSplitter.characterBudget(
            visibleHeight: Double(transcriptSize.height - 240),
            bubbleWidth: Double(bubbleTextWidth),
            lineHeight: Double(bodyLineHeight),
            averageGlyphWidth: Double(bodyLineHeight) * 0.42
        )
        return max(200, budget / 50 * 50)
    }

    /// Only the reply that completed while this screen watched pops
    /// in, and only once (task 907).
    private func popsIn(_ message: ChatMessage) -> Bool {
        message.id == liveReplyID && !poppedReplyIDs.contains(message.id)
    }

    private var typingIndicator: some View {
        TypingDots()
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(localized("Max is typing", table: "Chat")))
            .accessibilityIdentifier("chat-typing-row")
    }

    private func failureLine(_ text: String, alignment: HorizontalAlignment) -> some View {
        ChatNotice(icon: .alert, text: text, alignment: alignment)
    }
}

/// The schedule opened from a home chat's chip, with the session that loads it.
private struct ChatScheduleEditor: Identifiable {
    let session: SchedulesSession
    let schedule: Schedule
    var id: String { schedule.id }
}
