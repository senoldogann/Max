import SwiftUI

/// The full live viewer: the Browser / Desktop picker over the shared
/// streams, opened from the watch button, the mini player, a live card or
/// the Mac inspector's "Expand" window. It owns no stream of its own: the
/// views inside refcount the shared models, so closing the viewer never
/// stops a card or panel still on screen behind it.
public struct LiveViewerSheet: View {
    @Environment(\.dismiss) private var dismiss
    let browser: LiveViewModel
    let desktop: DesktopLiveViewModel
    /// Which stream the viewer opens on: the picture the owner was watching.
    /// The viewer is opened to watch, so it asks for the stream at once,
    /// and again whenever the owner picks the other one.
    @State private var selection: LivePanelSelection
    /// False in the Mac's separate viewer window, whose traffic lights
    /// already close it.
    let showsCloseButton: Bool
    /// The secret card waiting on the owner, bannered over the viewer so
    /// the full screen never hides what the run waits for. The same card
    /// as in the chat; its field starts empty here too.
    let pendingSecret: ChatSecretRequest?
    let onSaveSecret: (String, String) -> Void
    let onCancelSecret: (String) -> Void

    public init(
        browser: LiveViewModel,
        desktop: DesktopLiveViewModel,
        choice: LiveStreamChoice,
        showsCloseButton: Bool = true,
        pendingSecret: ChatSecretRequest? = nil,
        onSaveSecret: @escaping (String, String) -> Void = { _, _ in },
        onCancelSecret: @escaping (String) -> Void = { _ in }
    ) {
        self.browser = browser
        self.desktop = desktop
        self._selection = State(initialValue: LivePanelSelection(choice: choice, opensOnSelect: true))
        self.showsCloseButton = showsCloseButton
        self.pendingSecret = pendingSecret
        self.onSaveSecret = onSaveSecret
        self.onCancelSecret = onCancelSecret
    }

    public var body: some View {
        VStack(spacing: 12) {
            HStack {
                MaxTheme.text(localized("Live view", table: "Live"), style: .sheetTitle)
                Spacer()
                if showsCloseButton {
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
                    .accessibilityLabel(Text(localized("Close live view", table: "Live")))
                    .accessibilityIdentifier("live-viewer-close")
                }
            }
            if let pendingSecret {
                SecretRequestCard(
                    request: pendingSecret,
                    onSave: { value in onSaveSecret(pendingSecret.id, value) },
                    onCancel: { onCancelSecret(pendingSecret.id) }
                )
            }
            LivePanelView(browser: browser, desktop: desktop, selection: $selection)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .accessibilityIdentifier("live-viewer")
        #if os(macOS)
            .frame(minWidth: 480, minHeight: 360)
        #else
            .presentationDetents([.large])
        #endif
    }
}
