#if DEBUG
import SwiftUI

/// The sample conversation the previews use. No networking, no store.
private enum ChatPreviewData {
    static let conversation: [ChatMessage] = [
        ChatMessage(
            id: UUID(),
            role: .assistant,
            text: "Good morning. The **Acme** connector is set up, and I opened the dashboard you asked for.",
            date: Date.now.addingTimeInterval(-7_200),
            failure: nil
        ),
        ChatMessage(
            id: UUID(),
            role: .owner,
            text: "Teşekkürler. Bu sabahın özetini görebilir miyim?",
            date: Date.now.addingTimeInterval(-6_000),
            failure: nil
        ),
        ChatMessage(
            id: UUID(),
            role: .assistant,
            text: "Üç yeni e-posta var. İkisi fatura, biri toplantı daveti. Toplantıyı *takvime* ekledim; ayrıntılar `messages` klasöründe.",
            date: Date.now.addingTimeInterval(-5_400),
            failure: nil
        ),
        ChatMessage(
            id: UUID(),
            role: .owner,
            text: "Perfect. Please send the invoices summary to Ada tomorrow at 09:00.",
            date: Date.now.addingTimeInterval(-300),
            failure: nil
        ),
    ]
}

private struct BubblePreview: View {
    var body: some View {
        VStack(spacing: 12) {
            ForEach(ChatPreviewData.conversation) { message in
                MessageBubble(message)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(MaxTheme.ColorToken.background.color)
    }
}

private struct ComposerPreviewHost: View {
    @State private var text: String

    init(text: String) {
        _text = State(initialValue: text)
    }

    var body: some View {
        Composer(
            text: $text, placeholder: localized("Message", table: "Shared"), onSend: { text = "" }, onMic: {},
            onStop: nil, dictation: .idle, coveredByDrawer: false
        )
            .padding(MaxTheme.Spacing.screenMargin)
            .background(MaxTheme.ColorToken.background.color)
    }
}

private struct CardPreview: View {
    var body: some View {
        ActionCard(
            icon: .goals,
            title: "Scheduled a task",
            caption: "Every day at 10:16",
            actionTitle: "View the schedule",
            isDone: false,
            action: {}
        )
        .padding(MaxTheme.Spacing.screenMargin)
        .background(MaxTheme.ColorToken.background.color)
    }
}

/// A short conversation with a date separator and an action card.
private struct ChatTranscriptPreview: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ChatDateSeparator("Today")
                ForEach(ChatPreviewData.conversation) { message in
                    MessageBubble(message)
                }
                ActionCard(
                    icon: .chat,
                    title: "Connector added",
                    caption: "Acme · read-only access",
                    actionTitle: "Review permissions",
                    isDone: true,
                    action: {}
                )
                ChatDateSeparator(date: Date.now.addingTimeInterval(-86_400))
                MaxTheme.text(localized("No messages on this day.", table: "Chat"), style: .caption)
                    .frame(maxWidth: .infinity)
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
    }
}

/// A schedule's home chat: the run's quiet event line over its answer,
/// in both languages the screenshots check.
private struct ScheduledEventPreview: View {
    var body: some View {
        VStack(spacing: 12) {
            ScheduledEventLine("Sabah özeti · 08:30")
            MessageBubble(
                ChatMessage(
                    id: UUID(), role: .assistant,
                    text: "Üç yeni e-posta var; ikisi fatura, biri toplantı daveti.",
                    date: .now, failure: nil
                )
            )
            ScheduledEventLine("Morning summary · Yesterday 08:30")
            HStack(spacing: 8) {
                MaxTheme.verbatim("Morning summary", style: .body)
                Spacer()
                ScheduleChatIcon(isScheduled: true)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(MaxTheme.ColorToken.background.color)
    }
}

#Preview("Scheduled event line") {
    ScheduledEventPreview()
}

#Preview("Scheduled event line, dark") {
    ScheduledEventPreview()
        .preferredColorScheme(.dark)
}

#Preview("Message bubbles") {
    BubblePreview()
}

#Preview("Message bubbles, dark") {
    BubblePreview()
        .preferredColorScheme(.dark)
}

#Preview("Date separator") {
    ChatDateSeparator("Today")
        .padding()
        .background(MaxTheme.ColorToken.background.color)
}

#Preview("Composer, empty") {
    ComposerPreviewHost(text: "")
}

#Preview("Composer, empty, dark") {
    ComposerPreviewHost(text: "")
        .preferredColorScheme(.dark)
}

#Preview("Composer, with text") {
    ComposerPreviewHost(text: "Send the invoices summary to Ada tomorrow.")
}

#Preview("Composer, with text, dark") {
    ComposerPreviewHost(text: "Send the invoices summary to Ada tomorrow.")
        .preferredColorScheme(.dark)
}

#Preview("Action card") {
    CardPreview()
}

#Preview("Action card, dark") {
    CardPreview()
        .preferredColorScheme(.dark)
}

#Preview("Chat transcript") {
    ChatTranscriptPreview()
}

#Preview("Chat transcript, dark") {
    ChatTranscriptPreview()
        .preferredColorScheme(.dark)
}
#Preview("Approval card") {
    ApprovalCard(
        approval: ChatApproval(
            id: "preview", category: .send, categories: [.desktopControl, .send],
            summary: "Send the draft to Ada.",
            status: .pending, afterMessageID: nil, isDeciding: false, decisionError: nil
        ),
        onDecide: { _, _ in }
    )
    .padding(MaxTheme.Spacing.screenMargin)
    .background(MaxTheme.ColorToken.background.color)
}
#endif
