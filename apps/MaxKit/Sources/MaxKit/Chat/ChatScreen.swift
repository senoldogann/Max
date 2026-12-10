import SwiftUI

/// The chat column: the transcript, the run's failure if any, and the composer.
///
/// A reply that never arrived leaves its caption under the owner's message, where the
/// reply would have been, so an old failure stays with its message as the chat goes on.
public struct ChatScreen: View {
    @Bindable private var session: ChatSession

    public init(session: ChatSession) {
        self.session = session
    }

    public var body: some View {
        VStack(spacing: 0) {
            transcript
            Composer(
                text: $session.draft,
                onSend: { Task { await session.send() } },
                onMic: {},
                onAttach: nil
            )
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 12) {
                    ForEach(chatTimelineRows(session.transcript)) { row in
                        timelineRow(row)
                            .id(row.id)
                    }
                    if let failure = session.transcript.failure {
                        failureLine(failure)
                    }
                }
                .padding(MaxTheme.Spacing.screenMargin)
            }
            .defaultScrollAnchor(.bottom)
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
    private func timelineRow(_ row: ChatTimelineRow) -> some View {
        switch row {
        case .message(let message):
            VStack(spacing: 6) {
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
            ToolActivityList(presentation: presentation)
        }
    }

    private func failureLine(_ text: String) -> some View {
        MaxTheme.text(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
    }
}
