import SwiftUI

/// The close, save and share bars, split out of
/// `MediaViewer.swift` for the 400-line rule. `bars` is
/// internal, not private, because the body reads it there.
extension MediaViewer {
    /// Close at the top left; the caption and the save and share
    /// controls in a bottom bar over the picture scrim, once the
    /// bytes are here to save or share.
    var bars: some View {
        VStack(spacing: 0) {
            HStack {
                closeButton
                Spacer(minLength: 8)
            }
            Spacer(minLength: 0)
            if data != nil {
                bottomBar
            }
        }
        .safeAreaPadding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 6)
    }

    private var closeButton: some View {
        Button {
            dismiss()
        } label: {
            MaxIcon.close.view(size: MaxIcon.renderedSize)
                .frame(
                    width: MaxTheme.Spacing.chromeButtonSize,
                    height: MaxTheme.Spacing.chromeButtonSize
                )
        }
        .buttonStyle(MaxIconButtonStyle.picture)
        .accessibilityLabel(Text(localized("Close full screen", table: "Shared")))
        .accessibilityIdentifier("chat-media-close")
        #if os(macOS)
            .help(Text(localized("Close full screen", table: "Shared")))
        #endif
    }

    private var bottomBar: some View {
        VStack(spacing: 4) {
            if let caption = libraryExport?.caption ?? caption {
                Text(verbatim: caption)
                    .font(MaxTheme.TextStyle.caption.font)
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .multilineTextAlignment(.center)
            }
            HStack(spacing: 8) {
                saveButton
                Spacer(minLength: 8)
                shareControl
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(
            Color.black.opacity(MaxTheme.Shadow.pictureBarScrimOpacity),
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
        )
    }

    private var saveButton: some View {
        Button {
            save()
        } label: {
            barLabel(icon: .download, title: saveTitle)
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .disabled(isSaving || (libraryExport?.isPreparing ?? false))
        .accessibilityIdentifier("chat-media-save")
    }

    private var saveTitle: LocalizedStringResource {
        #if os(iOS)
            localized("Save to Photos", table: "Chat")
        #else
            localized("Save", table: "Shared")
        #endif
    }

    @ViewBuilder
    private var shareControl: some View {
        if let libraryExport {
            LibraryViewerShareButton(export: libraryExport, identifier: "chat-media-share",
                                     isDisabled: isSaving) {
                // Capture at the tap, before the task starts.
                let presentation = libraryExport.presentation
                Task {
                    await libraryExport.share(
                        presentation: presentation,
                        clear: clearForLibraryRefusal, dismiss: { dismiss() })
                }
            }
        } else if let tempFileURL {
            ShareLink(item: tempFileURL) {
                barLabel(icon: .share, title: localized("Share", table: "Chat"))
            }
            .buttonStyle(.plain)
            .maxPointerCursor()
            .accessibilityIdentifier("chat-media-share")
        }
    }

    private func barLabel(icon: MaxIcon, title: LocalizedStringResource) -> some View {
        HStack(spacing: 6) {
            icon.view(size: 20)
            Text(title)
                .font(MaxTheme.TextStyle.body.font)
        }
        .foregroundStyle(MaxTheme.ColorToken.cardText.color)
        .padding(.horizontal, 8)
        .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
        .contentShape(Rectangle())
    }
}
