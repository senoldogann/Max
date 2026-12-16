import SwiftUI

/// Shares the open chat as one Markdown document: the export text on the
/// system share sheet or sharing services. Disabled while the chat has
/// nothing to say.
public struct ChatShareControl: View {
    @Environment(\.locale) private var locale
    private let session: ChatSession

    public init(session: ChatSession) {
        self.session = session
    }

    public var body: some View {
        let formatter = chatExportDateFormatter(locale: locale)
        let text = chatExportText(
            messages: session.transcript.messages,
            title: "",
            labels: .localized(dateText: formatter.string(from:))
        )
        ShareLink(item: text) {
            Label {
                Text(String(localized: "Share chat", table: "Chat", bundle: .module))
            } icon: {
                MaxIcon.share.image
            }
        }
        .maxPointerCursor()
        .disabled(text.isEmpty)
    }
}

/// The date line over each message in an exported chat, in the reader's
/// locale: the day and the time, as the chat's own separators show them.
private func chatExportDateFormatter(locale: Locale) -> DateFormatter {
    let formatter = DateFormatter()
    formatter.locale = locale
    formatter.dateStyle = .medium
    formatter.timeStyle = .short
    return formatter
}
