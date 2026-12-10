import SwiftUI

/// The chat column: the transcript, the run's failure if any, and the composer.
///
/// A reply that never arrived leaves its caption under the owner's message, where the
/// reply would have been, so an old failure stays with its message as the chat goes on.
public struct ChatScreen: View {
    @Bindable private var session: ChatSession
    @Environment(\.calendar) private var calendar
    @Environment(\.locale) private var locale
    @State private var liveBrowser: LiveViewModel?
    @State private var transcriptViewportHeight: CGFloat = 0

    public init(session: ChatSession) {
        self.session = session
    }

    public var body: some View {
        VStack(spacing: 0) {
            transcript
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
                onAttach: nil,
                isRecording: session.dictation.state == .recording
            )
            .padding(MaxTheme.Spacing.screenMargin)
            .disabled(session.isReadOnly)
            dictationStatus
            readOnlyStatus
        }
        .background(MaxTheme.ColorToken.background.color)
        .sheet(item: $liveBrowser) { model in
            ChatBrowserSheet(model: model)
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
            MaxTheme.verbatim(error.localizedDescription, style: .caption, color: .destructive)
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
                    if showsChatTypingIndicator(session.transcript) {
                        typingIndicator
                    }
                    if let failure = session.transcript.failure {
                        failureLine(failure)
                    }
                }
                .padding(MaxTheme.Spacing.screenMargin)
                // A short chat sits at the bottom, next to the composer. This is layout, not
                // the scroll anchor's alignment role: on macOS that role draws the rows at the
                // bottom while clicks still land where they would sit at the top.
                .frame(minHeight: transcriptViewportHeight, alignment: .bottom)
            }
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(.bottom, for: .sizeChanges)
            .onScrollGeometryChange(for: CGFloat.self) { geometry in
                geometry.containerSize.height
            } action: { _, height in
                transcriptViewportHeight = height
            }
            // On iOS the keyboard covers the tab bar; dragging the transcript hides it.
            .scrollDismissesKeyboard(.immediately)
            .onChange(of: session.transcript.messages.last) { _, last in
                guard let last else { return }
                proxy.scrollTo(ChatTimelineRow.ID.message(last.id), anchor: .bottom)
            }
            .onChange(of: session.transcript.activities.last?.id) { _, last in
                guard last != nil else { return }
                proxy.scrollTo(ChatTimelineRow.ID.liveActivity, anchor: .bottom)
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
                MessageBubble(message)
                if let failure = message.failure {
                    failureLine(failure)
                }
            }
        case .approval(let approval):
            ApprovalCard(approval: approval) { allow in
                Task { await session.decideApproval(id: approval.id, allow: allow) }
            }
        case .activity(let presentation):
            if let caption = chatBrowserCaption(session.transcript), case .live(let steps) = presentation {
                if steps.count > 1 {
                    ToolActivityList(presentation: .live(Array(steps.dropLast())))
                }
                BrowserActivityCard(caption: caption) {
                    Task { await openBrowser() }
                }
            } else {
                ToolActivityList(presentation: presentation)
            }
        }
    }

    private func openBrowser() async {
        guard liveBrowser == nil, let model = await session.makeChatLiveView() else { return }
        liveBrowser = model
    }

    private var typingIndicator: some View {
        ChatBubbleLane(trailing: false) {
            HStack(spacing: 5) {
                ForEach(0..<3) { _ in
                    Circle()
                        .fill(MaxTheme.ColorToken.textSecondary.color)
                        .frame(width: 5, height: 5)
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.vertical, 12)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(localized("Max is typing")))
    }

    private func failureLine(_ text: String) -> some View {
        MaxTheme.verbatim(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
    }
}
