import SwiftUI

/// The chat column: the transcript, the run's failure if any, and the composer.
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
                        MessageBubble(message)
                            .id(message.id)
                    }
                    if let failure = session.transcript.failure {
                        MaxTheme.text(failure, style: .caption)
                            .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .textSelection(.enabled)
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
}
