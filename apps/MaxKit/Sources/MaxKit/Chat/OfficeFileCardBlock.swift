import SwiftUI
#if os(macOS)
    import AppKit
#endif

/// An office file card under a reply (task 865 slice 4): the Word, Excel
/// or PowerPoint file Max just made or changed, on the crisp opaque card
/// surface with a bare monochrome outline icon (decisions 7795 and 7808:
/// no glass, no haze, no colored icon tile, theme tokens only).
///
/// The file lives on the Mac: there the card opens it in its default app
/// or shows it in Finder; on the iPhone it only copies the path, never a
/// dead Open button.
public struct OfficeFileCardBlock: View {
    private let card: OfficeFileCard
    /// A failed Open, shown inline under the buttons; never silent
    /// (task 889).
    @State private var openFailed = false

    public init(_ card: OfficeFileCard) {
        self.card = card
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                MaxIcon.fileText
                    .view(size: MaxTheme.Spacing.captionIconSize)
                    .accessibilityHidden(true)
                Text(card.name)
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.TextStyle.rowTitle.colorToken.color)
                    .lineLimit(2)
                Text(actionText)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
                    .accessibilityIdentifier("office-file-card-action")
            }
            #if os(macOS)
                if openFailed {
                    MaxInlineError(
                        message: String(
                            localized: "Could not open the file. Try again.",
                            table: "Chat", bundle: .module
                        ),
                        action: MaxStateAction(
                            title: localized("Try again", table: "Shared"), isRunning: false
                        ) {
                            openFile()
                        }
                    )
                    .accessibilityIdentifier("office-file-card-open-error")
                }
            #endif
            if let line = detailLine {
                Text(line)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.TextStyle.caption.colorToken.color)
                    .lineLimit(2)
            }
            actions
        }
        .padding(12)
        .frame(maxWidth: maxWidth, alignment: .leading)
        .chatCardSurface()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("office-file-card")
    }

    @ViewBuilder
    private var actions: some View {
        #if os(macOS)
            HStack(spacing: 8) {
                ChatCardButton(title: localized("Open", table: "Chat"), fill: .link, ink: nil) {
                    openFile()
                }
                .disabled(card.fileURL == nil)
                .accessibilityIdentifier("office-file-card-open")
                ChatCardButton(
                    title: localized("Show in Finder", table: "Shared"),
                    fill: .surfaceMuted, ink: .textPrimary
                ) {
                    if let url = card.fileURL {
                        NSWorkspace.shared.activateFileViewerSelecting([url])
                    }
                }
                .disabled(card.fileURL == nil)
                .accessibilityIdentifier("office-file-card-finder")
            }
        #else
            ChatCardButton(
                title: localized("Copy path", table: "Chat"),
                fill: .surfaceMuted, ink: .textPrimary
            ) {
                if let verifiedPath = card.verifiedPath {
                    copyToClipboard(verifiedPath)
                }
            }
            .disabled(card.verifiedPath == nil)
            .accessibilityIdentifier("office-file-card-copy-path")
        #endif
    }

    #if os(macOS)
        private func openFile() {
            guard let url = card.fileURL else { return }
            openFailed = !NSWorkspace.shared.open(url)
        }
    #endif

    private var actionText: String {
        switch card.action {
        case .created:
            return String(localized: "Created", table: "Chat", bundle: .module)
        case .edited:
            return String(localized: "Edited", table: "Chat", bundle: .module)
        case .appended:
            return String(localized: "Appended", table: "Chat", bundle: .module)
        }
    }

    /// The summary, size and shortened path as one caption line; each
    /// part only when the item carried it.
    private var detailLine: String? {
        var parts: [String] = []
        if !card.summary.isEmpty {
            parts.append(card.summary)
        }
        if let sizeBytes = card.sizeBytes {
            parts.append(
                ByteCountFormatter.string(fromByteCount: Int64(sizeBytes), countStyle: .file)
            )
        }
        if !card.path.isEmpty {
            parts.append(card.path)
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// The Mac's chat column is wide; a card that spans it reads as a
    /// banner, so it keeps a card's width there. The iPhone uses the
    /// lane's width.
    private var maxWidth: CGFloat {
        #if os(macOS)
            520
        #else
            .infinity
        #endif
    }
}
