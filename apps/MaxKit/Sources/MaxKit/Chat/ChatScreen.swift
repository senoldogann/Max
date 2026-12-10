import SwiftUI

/// The chat column: the transcript, the run's failure if any, and the composer.
///
/// A reply that never arrived leaves its caption under the owner's message, where the
/// reply would have been, so an old failure stays with its message as the chat goes on.
public struct ChatScreen: View {
    @Bindable private var session: ChatSession

    private enum ScrollTarget: Hashable { case toolActivity }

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
                    approvalCards(after: nil)
                    ForEach(session.transcript.messages) { message in
                        if message.id == activityReplyID {
                            activityBlock
                        }
                        VStack(spacing: 6) {
                            MessageBubble(message)
                            if let failure = message.failure {
                                failureLine(failure)
                            }
                        }
                        .id(message.id)
                        approvalCards(after: message.id)
                    }
                    if activityReplyID == nil {
                        activityBlock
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
                proxy.scrollTo(last.id, anchor: .bottom)
            }
            .onChange(of: session.transcript.activities.last?.id) { _, last in
                guard last != nil else { return }
                proxy.scrollTo(ScrollTarget.toolActivity, anchor: .bottom)
            }
            .onChange(of: session.transcript.approvals.last?.id) { _, last in
                guard let last else { return }
                proxy.scrollTo(last, anchor: .bottom)
            }
        }
    }

    private var activityReplyID: UUID? {
        let transcript = session.transcript
        if transcript.isRunning { return transcript.streamingMessageID }
        guard let message = transcript.messages.last, message.role == .assistant else { return nil }
        return message.id
    }

    @ViewBuilder
    private var activityBlock: some View {
        let transcript = session.transcript
        if !transcript.activities.isEmpty {
            ToolActivityList(steps: transcript.activities, isRunning: transcript.isRunning)
                .id(ScrollTarget.toolActivity)
        }
    }

    /// The approval cards asked after one message, or before every message
    /// when `messageID` is nil.
    private func approvalCards(after messageID: UUID?) -> some View {
        let cards = session.transcript.approvals.filter { $0.afterMessageID == messageID }
        return ForEach(cards) { approval in
            ApprovalCard(approval: approval) { allow in
                Task { await session.decideApproval(id: approval.id, allow: allow) }
            }
            .id(approval.id)
        }
    }

    private func failureLine(_ text: String) -> some View {
        MaxTheme.text(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
    }
}
