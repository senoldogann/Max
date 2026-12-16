import SwiftUI

/// The daemon exposes the shared browser, not a run-specific frame. Opening the
/// sheet is explicit; nothing takes screenshots just to render a chat bubble.
public struct ChatBrowserSheet: View {
    @Environment(\.dismiss) private var dismiss
    let model: LiveViewModel
    /// The secret card waiting on the owner, bannered over the viewer
    /// so the full screen never hides what the run waits for. The same
    /// card as in the chat; its field starts empty here too.
    let pendingSecret: ChatSecretRequest?
    let onSaveSecret: (String, String) -> Void
    let onCancelSecret: (String) -> Void

    public init(
        model: LiveViewModel,
        pendingSecret: ChatSecretRequest? = nil,
        onSaveSecret: @escaping (String, String) -> Void = { _, _ in },
        onCancelSecret: @escaping (String) -> Void = { _ in }
    ) {
        self.model = model
        self.pendingSecret = pendingSecret
        self.onSaveSecret = onSaveSecret
        self.onCancelSecret = onCancelSecret
    }

    public var body: some View {
        VStack(spacing: 12) {
            HStack {
                MaxTheme.text(localized("Browser", table: "Shared"), style: .sheetTitle)
                Spacer()
                Button {
                    dismiss()
                } label: {
                    MaxIcon.close.image
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.maxPlain)
                .accessibilityLabel(Text(localized("Close browser", table: "Chat")))
            }
            if let pendingSecret {
                SecretRequestCard(
                    request: pendingSecret,
                    onSave: { value in onSaveSecret(pendingSecret.id, value) },
                    onCancel: { onCancelSecret(pendingSecret.id) }
                )
            }
            LiveBrowserView(model: model)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        #if os(macOS)
            .frame(minWidth: 480, minHeight: 360)
        #else
            .presentationDetents([.large])
        #endif
    }
}
