import SwiftUI

/// The daemon exposes the shared browser, not a run-specific frame. Opening the
/// sheet is explicit; nothing takes screenshots just to render a chat bubble.
public struct ChatBrowserSheet: View {
    @Environment(\.dismiss) private var dismiss
    let model: LiveViewModel

    public init(model: LiveViewModel) {
        self.model = model
    }

    public var body: some View {
        VStack(spacing: 12) {
            HStack {
                MaxTheme.text(localized("Shared browser"), style: .sheetTitle)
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
                .buttonStyle(.plain)
                .accessibilityLabel(Text(localized("Close browser")))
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
