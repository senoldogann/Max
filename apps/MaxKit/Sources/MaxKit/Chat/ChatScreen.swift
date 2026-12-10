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
                    ForEach(session.transcript.messages) { message in
                        VStack(spacing: 6) {
                            MessageBubble(message)
                            if let failure = message.failure {
                                failureLine(failure)
                            }
                        }
                        .id(message.id)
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
        }
    }

    private func failureLine(_ text: String) -> some View {
        MaxTheme.text(text, style: .caption, color: .destructive)
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
    }
}
