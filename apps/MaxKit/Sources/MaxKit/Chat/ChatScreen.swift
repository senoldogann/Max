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
    @Bindable private var session: ChatSession
    @Environment(\.calendar) private var calendar
    @Environment(\.locale) private var locale
    /// The open drawer hides the composer; it keeps its place so the transcript never moves.
    @Environment(\.maxIsBehindDrawer) private var isBehindDrawer
    /// What the scroll view is doing, so layout and the transcript's own
    /// scrolls are never read as the owner scrolling away.
    @State private var scrollMotion: ChatScrollMotion = .idle
    /// The owner's drag or fling in progress, judged from where it began.
    @State private var drag: ChatScrollDrag?
    /// Where the owner reads (at the bottom, where a size change, the
    /// keyboard and the composer keep them and what Max adds scrolls into
    /// view; scrolled up, a size change keeps the top row instead), the
    /// jump circle, and the transcript's own glide to its end.
    @State private var scroll = chatScrollStateAtEnd
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Reply bubbles that already popped in, so scrolling never replays one.
    @State private var poppedReplyIDs: Set<UUID> = []
    /// The full browser sheet, on the same shared model as the live card.
    @State private var showingBrowserSheet = false
    public init(session: ChatSession) {
        self.session = session
    }

    public var body: some View {
        transcript
            .background(MaxTheme.ColorToken.background.color)
    }

    /// The composer and the status lines under it, in the bottom safe-area bar so the
    /// transcript scrolls under them. The bar has no background of its own; only the
    /// composer capsule and the offline row keep their opaque `surface` fills.
    private var composerArea: some View {
        VStack(spacing: 8) {
            Composer(
                text: draftBinding,
                placeholder: session.isReadOnly ? localized("Max is offline") : localized("Message"),
                onSend: {
                    Task {
                        await session.send(
                            spoken: session.draftIsDictated,
                            language: storedDictationLocaleIdentifier(defaults: .standard)
                        )
                    }
                },
                onMic: { Task { await session.toggleDictation() } },
                // A second tap while the stop is in flight is ignored by the session.
                onStop: session.canStopRun ? { Task { await session.stopCurrentRun() } } : nil,
                isRecording: session.dictation.state == .recording,
                focusRequested: session.isComposerFocusRequested,
                onFocused: { session.composerFocusHandled() }
            )
            .disabled(session.isReadOnly)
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
            ChatOfflineRow(
                savedText: relativeTimeText(savedAt, now: .now, calendar: .current, locale: locale),
                isRetrying: session.isLoading,
                onRetry: { Task { await session.start() } }
            )
        }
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
                    if scroll.showsJumpToEnd {
                        ChatJumpToEndButton { jumpToEnd(proxy) }
                            .padding(.bottom, 8)
                            .transition(.opacity)
                    }
                }
                // Only the circle fades; the transcript itself never animates.
                .animation(.easeOut(duration: 0.2), value: scroll.showsJumpToEnd)
            }
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(sizeChangeAnchor, for: .sizeChanges)
            .onScrollGeometryChange(for: ChatScrollMetrics.self, of: ChatScrollMetrics.init) { old, new in
                followGeometry(from: old, to: new, proxy: proxy)
            }
            .onScrollPhaseChange { _, phase, context in
                scrollPhaseChanged(to: phase, metrics: ChatScrollMetrics(context.geometry), proxy: proxy)
            }
            // Opening a chat, switching to another one or coming back to it
            // lands at its end, cached or fresh, short or long.
            .onAppear { landAtEnd(proxy) }
            .onChange(of: session.openConversationID) { landAtEnd(proxy) }
            // On iOS the keyboard covers the tab bar; dragging the transcript hides it.
            .scrollDismissesKeyboard(.immediately)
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

    /// One change of the transcript's geometry: where the owner reads, the
    /// jump circle, and the end kept above the composer. The keyboard
    /// rising, the composer growing and rows, cards or the live card taking
    /// their real heights all keep an owner reading at the bottom there,
    /// through this one rule. State is written only when it changed, and
    /// none of it is a length the layout reads.
    private func followGeometry(from old: ChatScrollMetrics, to new: ChatScrollMetrics, proxy: ScrollViewProxy) {
        let step = chatScrollStep(
            from: old, to: new, state: scroll, motion: scrollMotion, drag: drag,
            restingMovesMayBeOwner: chatScrollRestingMovesMayBeOwner
        )
        // No withAnimation here: an animated transaction from a geometry
        // callback animates the whole transcript, not just the circle.
        if step.state != scroll {
            scroll = step.state
        }
        if step.scrollsToEnd {
            scrollToEnd(proxy, animated: false)
        }
    }

    /// The owner touching the transcript starts a drag and ends the
    /// transcript's own scroll; a scroll coming to rest lands at the end
    /// when the owner reads there, or when the offset was left past the
    /// content's end.
    private func scrollPhaseChanged(to phase: ScrollPhase, metrics: ChatScrollMetrics, proxy: ScrollViewProxy) {
        let motion = ChatScrollMotion(phase)
        scrollMotion = motion
        drag = chatScrollDrag(drag, motion: motion, metrics: metrics, atBottom: scroll.atBottom)
        guard motion != .animating else { return }
        var next = scroll
        next.scrollingToEnd = false
        if motion == .idle && chatScrollRestsPastEnd(metrics) {
            next.atBottom = true
        }
        if next != scroll {
            scroll = next
        }
        if motion == .idle && chatScrollSettlesAtEnd(metrics, atBottom: next.atBottom) {
            scrollToEnd(proxy, animated: false)
        }
    }

    /// The jump circle: the owner reads at the bottom from the tap on, so
    /// rows measuring on the way keep the end in view instead of the row
    /// the owner was reading.
    private func jumpToEnd(_ proxy: ScrollViewProxy) {
        scroll.atBottom = true
        scrollToEnd(proxy, animated: !reduceMotion)
    }

    /// A chat opened or came back: the owner reads at its end again, so the
    /// rows measuring their real heights afterwards keep the end in view.
    private func landAtEnd(_ proxy: ScrollViewProxy) {
        scroll = chatScrollStateAtEnd
        scrollToEnd(proxy, animated: false)
    }

    /// Scrolls the content's end to the bottom, above the composer: the only
    /// way the transcript scrolls itself. It aims at the end marker, never at
    /// a lazy row whose frame may still be an estimate while the keyboard
    /// moves (see `ChatTranscriptEndMarker`).
    private func scrollToEnd(_ proxy: ScrollViewProxy, animated: Bool) {
        if animated {
            scroll.scrollingToEnd = true
            withAnimation { proxy.scrollTo(ChatTranscriptEndMarker.id, anchor: .bottom) }
        } else {
            proxy.scrollTo(ChatTranscriptEndMarker.id, anchor: .bottom)
        }
    }

    /// Scrolls to the transcript's last item when the change calls for it:
    /// always for the owner's own send and a new approval, and for the rest
    /// of Max's additions only when the owner reads at the bottom. Only the
    /// dots animate in.
    private func followTail(from old: ChatScrollTail, to new: ChatScrollTail, proxy: ScrollViewProxy) {
        guard chatScrollFollowsTail(from: old, to: new, atBottom: scroll.atBottom) else { return }
        scrollToEnd(proxy, animated: chatScrollAnimatesTail(from: old, to: new))
    }

    @ViewBuilder
    private func timelineRow(
        _ row: ChatTimelineRow, separators: [UUID: ChatTimeSeparator]
    ) -> some View {
        switch row {
        case .message(let message):
            messageRow(message, separator: separators[message.id])
        case .approval(let approval):
            ApprovalCard(approval: approval) { allow in
                Task { await session.decideApproval(id: approval.id, allow: allow) }
            }
        }
    }

    /// One message with what hangs under it: its time separator above, and
    /// the waiting caption, the failure and the review button below, on the
    /// message's own side.
    private func messageRow(_ message: ChatMessage, separator: ChatTimeSeparator?) -> some View {
        VStack(spacing: 8) {
            if let separator {
                ChatDateSeparator(separator.label(calendar: calendar, locale: locale, now: .now))
                    .padding(.bottom, 4)
            }
            MessageBubble(message, popsIn: popsIn(message)) {
                // Mark it after the pop, so the mark cannot cut it short.
                Task {
                    try? await Task.sleep(for: .milliseconds(450))
                    poppedReplyIDs.insert(message.id)
                }
            }
            .equatable()
            if message.runState == .queued {
                MaxTheme.text(localized("Waiting in line"), style: .caption, color: .textSecondary)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .accessibilityIdentifier("chat-message-queued")
            }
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

    /// Only the reply that just completed pops in, and only once.
    private func popsIn(_ message: ChatMessage) -> Bool {
        message.id == session.transcript.completedReplyID
            && !poppedReplyIDs.contains(message.id)
    }

    /// The size-change anchor for where the owner is reading: the bottom
    /// when they are there, the top when they scrolled up.
    private var sizeChangeAnchor: UnitPoint {
        switch chatScrollSizeChangeAnchor(atBottom: scroll.atBottom) {
        case .bottom: .bottom
        case .top: .top
        }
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
