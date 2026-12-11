import SwiftUI

/// The chat column: the transcript, the run's failure if any, and the composer.
///
/// The transcript scrolls under the top chrome and under the composer: the composer sits in a
/// bottom safe-area inset with no background of its own, and the platform soft edge fades rows
/// at both ends instead of cutting them off under the chrome or the composer.
///
/// A reply that never arrived leaves its caption under the owner's message, where the
/// reply would have been, so an old failure stays with its message as the chat goes on.
public struct ChatScreen: View {
    @Bindable private var session: ChatSession
    @Environment(\.calendar) private var calendar
    @Environment(\.locale) private var locale
    @State private var transcriptViewportHeight: CGFloat = 0
    /// The topmost visible row: the scroll position's identity, so a
    /// re-layout (an appearance change) keeps that row in view.
    @State private var topRowID: ChatTimelineRow.ID?
    /// Whether the owner is reading at the bottom, where a size change
    /// keeps them; scrolled up, a size change keeps the top row instead.
    @State private var atBottom = true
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

    /// The composer and the status lines under it, in the bottom safe-area inset so the
    /// transcript scrolls under them. The inset has no background of its own; only the
    /// composer capsule keeps its opaque `surface` fill.
    private var composerArea: some View {
        VStack(spacing: 0) {
            Composer(
                text: draftBinding,
                onSend: {
                    Task {
                        await session.send(
                            spoken: session.draftIsDictated,
                            language: storedDictationLocaleIdentifier(defaults: .standard)
                        )
                    }
                },
                onMic: { Task { await session.toggleDictation() } },
                isRecording: session.dictation.state == .recording
            )
            .padding(MaxTheme.Spacing.screenMargin)
            .disabled(session.isReadOnly)
            dictationStatus
            readOnlyStatus
        }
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

    /// The cached-history line under the composer, with a way back to the live chat.
    @ViewBuilder
    private var readOnlyStatus: some View {
        if session.isReadOnly, let savedAt = session.cacheSavedAt {
            let saved = relativeTimeText(savedAt, now: .now, calendar: .current, locale: locale)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(
                    localized("Max is not reachable. Showing saved history (\(saved))."),
                    style: .caption, color: .textSecondary
                )
                Button {
                    Task { await session.start() }
                } label: {
                    Text("Try again", bundle: .module)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, 8)
        }
    }

    /// The dictation download or failure, if any, under the composer.
    @ViewBuilder
    private var dictationStatus: some View {
        if session.dictation.state == .downloading {
            MaxTheme.text(localized("Downloading the dictation model…"), style: .caption, color: .textSecondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.bottom, 8)
        } else if let error = session.dictationError {
            MaxTheme.verbatim(ownerFacingErrorText(for: error), style: .caption, color: .destructive)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.bottom, 8)
        }
    }

    private var transcript: some View {
        let separators = chatTimeSeparators(session.transcript.messages, calendar: calendar)
        return ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 12) {
                    ForEach(chatTimelineRows(session.transcript)) { row in
                        timelineRow(row, separators: separators)
                            .id(row.id)
                    }
                    if showsChatTypingIndicator(session.transcript)
                        && !showsLiveBrowserCard(session.transcript)
                    {
                        typingIndicator
                            .id(ChatTimelineRow.ID.typingIndicator)
                    }
                    if let failure = session.transcript.failure {
                        failureLine(failure)
                    }
                    liveBrowserCard
                }
                .padding(MaxTheme.Spacing.screenMargin)
                // A short chat sits at the bottom, next to the composer. This is layout, not
                // the scroll anchor's alignment role: on macOS that role draws the rows at the
                // bottom while clicks still land where they would sit at the top.
                .frame(minHeight: transcriptViewportHeight, alignment: .bottom)
                .scrollTargetLayout()
            }
            .scrollPosition(id: $topRowID, anchor: .top)
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(sizeChangeAnchor, for: .sizeChanges)
            .onScrollGeometryChange(for: ChatScrollSnapshot.self) { geometry in
                ChatScrollSnapshot(
                    viewportHeight: geometry.containerSize.height,
                    atBottom: chatIsAtBottom(
                        visibleBottom: Double(
                            geometry.contentOffset.y + geometry.containerSize.height
                                - geometry.contentInsets.bottom
                        ),
                        contentHeight: Double(geometry.contentSize.height)
                    )
                )
            } action: { _, snapshot in
                transcriptViewportHeight = snapshot.viewportHeight
                atBottom = snapshot.atBottom
            }
            // On iOS the keyboard covers the tab bar; dragging the transcript hides it.
            .scrollDismissesKeyboard(.immediately)
            // The transcript scrolls under the top chrome and under the composer; the
            // platform soft edge fades rows at both ends instead of cutting them off.
            .scrollEdgeEffectStyle(.soft, for: [.top, .bottom])
            .safeAreaInset(edge: .bottom, spacing: 0) {
                composerArea
            }
            // Scroll as a bubble pops in, not while its text is collected.
            .onChange(of: lastVisibleChatMessageID(session.transcript)) { _, last in
                guard let last else { return }
                proxy.scrollTo(ChatTimelineRow.ID.message(last), anchor: .bottom)
            }
            // The dots sit under the owner's bubble; bring them into view when a run starts.
            .onChange(of: showsChatTypingIndicator(session.transcript)) { _, shows in
                guard shows else { return }
                withAnimation {
                    proxy.scrollTo(ChatTimelineRow.ID.typingIndicator, anchor: .bottom)
                }
            }
            // The card is the last item; bring it into view when it shows.
            // No animation: Reduce Motion keeps the transcript still.
            .onChange(of: showsLiveBrowserCard(session.transcript)) { _, shows in
                guard shows else { return }
                proxy.scrollTo(ChatTimelineRow.ID.liveBrowserCard, anchor: .bottom)
            }
            .onChange(of: session.transcript.approvals.last?.id) { _, last in
                guard let last else { return }
                proxy.scrollTo(ChatTimelineRow.ID.approval(last), anchor: .bottom)
            }
        }
    }

    @ViewBuilder
    private func timelineRow(
        _ row: ChatTimelineRow, separators: [UUID: ChatTimeSeparator]
    ) -> some View {
        switch row {
        case .message(let message):
            VStack(spacing: 12) {
                if let separator = separators[message.id] {
                    ChatDateSeparator(separator.label(calendar: calendar, locale: locale, now: .now))
                }
                MessageBubble(message, popsIn: popsIn(message)) {
                    // Mark it after the pop, so the mark cannot cut it short.
                    Task {
                        try? await Task.sleep(for: .milliseconds(450))
                        poppedReplyIDs.insert(message.id)
                    }
                }
                if message.runState == .queued {
                    MaxTheme.text(localized("Waiting in line"), style: .caption, color: .textSecondary)
                        .frame(maxWidth: .infinity, alignment: .trailing)
                        .accessibilityIdentifier("chat-message-queued")
                }
                if let failure = message.failure {
                    failureLine(failure)
                }
                if message.needsSendReview {
                    Button {
                        session.reviewPendingMessage(message.id)
                    } label: {
                        Text(localized("Review draft"))
                    }
                    .disabled(session.isReadOnly || !session.draft.isEmpty)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
        case .approval(let approval):
            ApprovalCard(approval: approval) { allow in
                Task { await session.decideApproval(id: approval.id, allow: allow) }
            }
        }
    }

    /// Only the reply that just completed pops in, and only once.
    private func popsIn(_ message: ChatMessage) -> Bool {
        message.id == session.transcript.completedReplyID
            && !poppedReplyIDs.contains(message.id)
    }

    /// The size-change anchor for where the owner is reading: the bottom
    /// when they are there, the topmost row when they scrolled up.
    private var sizeChangeAnchor: UnitPoint {
        switch chatScrollSizeChangeAnchor(atBottom: atBottom) {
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

    private func failureLine(_ text: String) -> some View {
        MaxTheme.verbatim(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
    }
}

/// What the transcript's scroll geometry reports back: the viewport
/// height the short-chat layout needs, and whether the owner is at the
/// bottom. Equatable so scrolling only re-renders when one of them flips.
private struct ChatScrollSnapshot: Equatable {
    var viewportHeight: CGFloat
    var atBottom: Bool
}

/// Three dots pulsing big to small in turn while Max works or a reply is
/// being collected. Reduce Motion keeps the static dots.
private struct TypingDots: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ChatBubbleLane(trailing: false) {
            HStack(spacing: 5) {
                ForEach(0..<3, id: \.self) { index in
                    dot(index)
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.vertical, 12)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
        }
    }

    @ViewBuilder
    private func dot(_ index: Int) -> some View {
        if reduceMotion {
            circle(scale: 1, opacity: 1)
        } else {
            TimelineView(.animation) { context in
                let pulse = Self.pulse(at: context.date, index: index)
                circle(scale: 0.55 + 0.45 * pulse, opacity: 0.4 + 0.6 * pulse)
            }
        }
    }

    private func circle(scale: CGFloat, opacity: Double) -> some View {
        Circle()
            .fill(MaxTheme.ColorToken.textSecondary.color)
            .frame(width: 5, height: 5)
            .scaleEffect(scale)
            .opacity(opacity)
    }

    /// 1 at the dot's turn, 0 half a cycle later; each dot starts 0.15 s
    /// after the one before it, on a 0.9 s cycle.
    private static func pulse(at date: Date, index: Int) -> Double {
        let cycle = 0.9
        let local = (date.timeIntervalSinceReferenceDate - Double(index) * 0.15)
            .truncatingRemainder(dividingBy: cycle)
        return 0.5 + 0.5 * cos(2 * Double.pi * local / cycle)
    }
}
