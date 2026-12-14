import SwiftUI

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
    // `ChatScreenScroll.swift` read the run a feed row or a push
    // asked to scroll to.
    @Bindable var session: ChatSession
    @Environment(\.calendar) private var calendar
    @Environment(\.locale) private var locale
    /// The open drawer hides the composer; it keeps its place so the transcript never moves.
    @Environment(\.maxIsBehindDrawer) private var isBehindDrawer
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
    /// The full browser sheet, on the same shared model as the live card.
    @State private var showingBrowserSheet = false
    /// Whether the composer's field holds the keyboard focus. The Mac number
    /// keys answer a question only while it does not, so typing is never
    /// swallowed by a tap target.
    @FocusState private var composerFocused: Bool
    public init(session: ChatSession) {
        self.session = session
    }

    public var body: some View {
        transcript
            .background(MaxTheme.ColorToken.background.color)
            // The notice travels with the alert, so its sentence stays on
            // screen while the alert closes.
            .alert(
                Text(localized("Chat deleted")),
                isPresented: noticeBinding,
                presenting: session.notice
            ) { _ in
                Button(String(localized: "OK", bundle: .module)) { session.dismissNotice() }
            } message: { notice in
                Text(verbatim: notice.text)
            }
    }

    /// The composer and the status lines under it, in the bottom safe-area bar so the
    /// transcript scrolls under them. The bar has no background of its own; only the
    /// composer's surface and the offline row keep their opaque `surface` fills.
    private var composerArea: some View {
        VStack(spacing: 8) {
            if session.editingMessageID != nil {
                ChatEditingRow(onCancel: { session.cancelEditingMessage() })
            }
            Composer(
                text: draftBinding,
                placeholder: composerPlaceholder,
                onSend: {
                    Task {
                        await session.send(
                            spoken: session.draftIsDictated,
                            language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
                        )
                    }
                },
                onMic: { Task { await session.toggleDictation() } },
                // A second tap while the stop is in flight is ignored by the session.
                onStop: session.canStopRun ? { Task { await session.stopCurrentRun() } } : nil,
                dictation: session.dictation.state,
                focusRequested: session.isComposerFocusRequested,
                onFocused: { session.composerFocusHandled() },
                isFocused: $composerFocused
            )
            .disabled(!session.canCompose)
            dictationStatus
            readOnlyStatus
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, 8)
        .padding(.bottom, 10)
        // On the Mac, the composer's edges line up with the transcript column.
        .readableColumn()
        // The card needs its shared model before it can render a frame: create
        // it when the card first shows, and keep it with the session after.
        .task(id: showsLiveBrowserCard(session.transcript)) {
            if showsLiveBrowserCard(session.transcript) {
                _ = await session.makeLiveBrowserModel()
            }
        }
        .sheet(isPresented: $showingBrowserSheet) {
            if let model = session.liveBrowserModel {
                ChatBrowserSheet(model: model)
            }
        }
    }

    /// What the empty composer says: it writes as usual while Max answers,
    /// says the message will wait while the chat is offline but can still
    /// take one, and says Max is offline where it cannot.
    private var composerPlaceholder: LocalizedStringResource {
        if !session.isReadOnly { return localized("Message") }
        return session.canCompose ? localized("Offline. Sends when Max is back.") : localized("Max is offline")
    }

    /// The text field's binding: writes go through the session so an edit clears the
    /// dictated flag.
    private var draftBinding: Binding<String> {
        Binding(
            get: { session.draft },
            set: { session.setDraft($0) }
        )
    }

    /// The saved-history line under the composer, with a way back to the live chat.
    @ViewBuilder
    private var readOnlyStatus: some View {
        if session.isReadOnly, let savedAt = session.cacheSavedAt {
            // One instant for the cause and for the times the line shows.
            let now = Date.now
            ChatOfflineRow(
                notice: chatOfflineNotice(
                    cause: session.lostCause(now: now),
                    savedAt: savedAt,
                    now: now,
                    calendar: calendar,
                    locale: locale
                ),
                isRetrying: session.isLoading,
                onRetry: { Task { await session.start() } }
            )
        }
    }

    /// The session's one-time notice, as an alert the owner dismisses.
    private var noticeBinding: Binding<Bool> {
        Binding(
            get: { session.notice != nil },
            set: { isPresented in if !isPresented { session.dismissNotice() } }
        )
    }

    /// The dictation download or failure, if any, under the composer.
    @ViewBuilder
    private var dictationStatus: some View {
        if session.dictation.state == .downloading {
            MaxTheme.text(localized("Downloading the dictation model…"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        } else if let error = session.dictationError {
            ChatNotice(
                icon: .alert, iconColor: .destructive, text: ownerFacingErrorText(for: error),
                alignment: .leading
            )
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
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
            liveBrowserCard
        }
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                transcriptContent
            }
            .overlay {
                if showsChatEmptyState(session.transcript) && !session.isReadOnly {
                    ChatEmptyState(isLoading: session.isLoading)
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
                    }
                }
                // Only the circle fades; the transcript itself never animates.
                .animation(.easeOut(duration: 0.2), value: showsJumpToEnd)
            }
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(sizeChangeAnchor.unitPoint, for: .sizeChanges)
            .onScrollGeometryChange(for: ChatScrollMetrics.self, of: ChatScrollMetrics.init) { old, new in
                followGeometry(from: old, to: new, proxy: proxy)
            }
            .onScrollPhaseChange { _, phase, context in
                scrollPhaseChanged(to: phase, metrics: ChatScrollMetrics(context.geometry), proxy: proxy)
            }
            // Opening a chat, switching to another one or coming back to it
            // lands at its end, cached or fresh, short or long.
            .onAppear { land(proxy) }
            .onChange(of: session.openConversationID) { land(proxy) }
            // A feed row or a finished run's push opened this chat at
            // one run: scroll to that run's event line (task 567).
            .onChange(of: session.scrollRequestCount) { scrollToRun(proxy) }
            // On iOS the keyboard covers the tab bar; dragging the transcript hides it.
            .scrollDismissesKeyboard(.immediately)
            // The Mac's 1 to 4 answer the newest waiting question, but only
            // while the composer does not hold the keyboard focus.
            .onKeyPress { press in answerWithDigit(press) }
            // The transcript scrolls under the top chrome and under the composer; the
            // platform soft edge fades rows at both ends instead of cutting them off.
            .scrollEdgeEffectStyle(.soft, for: [.top, .bottom])
            .safeAreaBar(edge: .bottom, spacing: 0) {
                composerArea
                    .opacity(isBehindDrawer ? 0 : 1)
                    .accessibilityHidden(isBehindDrawer)
            }
            // A bubble popping in, the dots starting, the card showing or an approval
            // appearing all scroll to the content's end, so a bubble that pops in above
            // the live card never pushes the card off screen. Not while text is collected.
            .onChange(of: chatScrollTail(session.transcript)) { old, new in
                followTail(from: old, to: new, proxy: proxy)
            }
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
    private var transcriptContent: some View {
        ZStack(alignment: .bottom) {
            Color.clear
                .containerRelativeFrame(.vertical)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            VStack(spacing: 0) {
                timelineStack
                    .padding(MaxTheme.Spacing.screenMargin)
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
        case .approval(let approval):
            ApprovalCard(approval: approval) { allow in
                Task { await session.decideApproval(id: approval.id, allow: allow) }
            }
        }
    }

    /// Whether the message is a reply the owner can copy, share or hear.
    private func offersReplyActions(_ message: ChatMessage) -> Bool {
        !message.role.isOwner && !message.text.isEmpty
    }

    /// The bubble, with the message's menu when this message can be revised.
    /// A menu is attached only when it has something in it, so a chat that
    /// cannot revise a message opens no empty menu.
    @ViewBuilder
    private func messageBubble(_ message: ChatMessage) -> some View {
        let bubble = MessageBubble(
            message,
            popsIn: popsIn(message),
            numberedQuestionID: numberedQuestionID(for: message),
            onChooseQuestion: { question, option in answer(question, option) },
            onPopped: {
                // Mark it after the pop, so the mark cannot cut it short.
                Task {
                    try? await Task.sleep(for: .milliseconds(450))
                    poppedReplyIDs.insert(message.id)
                }
            }
        )
        .equatable()
        if session.canRevise(message) || offersReplyActions(message) {
            bubble.contextMenu { messageMenu(message) }
        } else {
            bubble
        }
    }

    /// What the owner can do with one message: edit their own text, or ask for
    /// another answer to the turn, from either side of it.
    @ViewBuilder
    private func messageMenu(_ message: ChatMessage) -> some View {
        if offersReplyActions(message) {
            Button { copyToClipboard(MarkdownRenderCache.spokenText(for: message.text)) } label: { Text(localized("Copy text")) }
            Button { copyToClipboard(message.text) } label: { Text(localized("Copy Markdown")) }
            ShareLink(item: message.text) { Text(localized("Share")) }
            if session.isSpeakingReply {
                Button { toggleReadAloud(message) } label: { Text(localized("Stop speaking")) }
            } else {
                Button { toggleReadAloud(message) } label: { Text(localized("Read Aloud")) }
            }
        }
        if session.canRevise(message) {
            if message.role.isOwner {
                Button {
                    session.beginEditingMessage(message.id)
                } label: {
                    Text(localized("Edit"))
                }
                // The message's text goes into the composer, so it waits for an
                // empty one: a half-typed message is never thrown away.
                .disabled(!session.canMoveToComposer)
            }
            Button {
                Task { await session.askAgain(messageID: message.id) }
            } label: {
                Text(localized("Ask again"))
            }
        }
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
            // The event line carries its own day and time, so the
            // separator above it would say the time twice.
            if let separator, !isEvent {
                ChatDateSeparator(separator.label(calendar: calendar, locale: locale, now: .now))
                    .padding(.bottom, 4)
            }
            if isEvent {
                ScheduledEventLine(
                    scheduledEventText(message, calendar: calendar, locale: locale, now: .now)
                )
            } else {
                messageBubble(message)
            }
            queuedCaptionLine(for: message)
            if let failure = message.failure {
                failureLine(failure, alignment: message.role.isOwner ? .trailing : .leading)
            }
            if message.needsSendReview {
                MaxStateButton(
                    action: MaxStateAction(
                        title: localized("Review draft"), isRunning: false,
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
            MaxTheme.text(localized("Waiting in line"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .trailing)
                .accessibilityIdentifier("chat-message-queued")
        case .waitingToSend:
            MaxTheme.text(localized("Waiting to send"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .trailing)
                .accessibilityIdentifier("chat-message-waiting-to-send")
        case nil:
            EmptyView()
        }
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

    /// A tap on an option, or a number key: the label becomes the owner's next
    /// message. No `reply_to` in v1, so the label alone carries the answer.
    private func answer(_ question: AskQuestion, _ option: QuestionOption) {
        guard !session.isReadOnly, !question.isAnswered else { return }
        session.setDraft(option.label)
        Task {
            await session.send(
                spoken: false,
                language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
            )
        }
    }

    /// A digit answers the newest waiting question; anything else is ignored,
    /// and a focused composer keeps its keys.
    private func answerWithDigit(_ press: KeyPress) -> KeyPress.Result {
        guard !composerFocused, !session.isReadOnly, let newest = newestQuestion,
            let digit = press.characters.first, "1234".contains(digit),
            let option = newest.question.options.first(where: { $0.id == String(digit) })
        else { return .ignored }
        answer(newest.question, option)
        return .handled
    }

    /// Only the reply that just completed pops in, and only once.
    private func popsIn(_ message: ChatMessage) -> Bool {
        message.id == session.transcript.completedReplyID
            && !poppedReplyIDs.contains(message.id)
    }

    /// The live card as the transcript's last item: the run's browser, while
    /// it is still going. Nothing when the run never browsed, or has ended.
    @ViewBuilder
    private var liveBrowserCard: some View {
        if showsLiveBrowserCard(session.transcript),
            let model = session.liveBrowserModel,
            let step = liveBrowserStepText(for: session.transcript, locale: locale)
        {
            LiveBrowserCard(model: model, stepText: step) {
                showingBrowserSheet = true
            }
            .id(ChatTimelineRow.ID.liveBrowserCard)
        }
    }

    private var typingIndicator: some View {
        TypingDots()
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(localized("Max is typing")))
    }

    private func failureLine(_ text: String, alignment: HorizontalAlignment) -> some View {
        ChatNotice(icon: .alert, iconColor: .destructive, text: text, alignment: alignment)
    }
}
