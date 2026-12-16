import SwiftUI

/// One library item's detail (task 863): preview, name and caption
/// facts, and Go to chat. The preview opens the picture or video
/// viewer. Share and Save/Show actions follow in the next patch.
struct LibraryDetail: View {
    let item: LibraryEntry
    let loader: AttachmentLoader
    let onOpenConversation: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var picture: CGImage?
    @State private var viewingImage = false
    @State private var viewingVideo = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                closeRow
                preview
                MaxTheme.verbatim(item.name, style: .rowTitle)
                    .padding(.top, 16)
                MaxTheme.verbatim(item.captionText, style: .caption, color: .textSecondary)
                    .padding(.top, 3)
                actions
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityIdentifier("library-detail")
        #if os(macOS)
            .frame(minWidth: 420, minHeight: 520)
        #endif
        .task(id: "\(item.id)|\(loader.isAvailable)") { await loadPreview() }
        #if os(iOS)
            .fullScreenCover(isPresented: $viewingImage) {
                MediaViewer(attachment: item.chatAttachment, loader: loader)
            }
            .fullScreenCover(isPresented: $viewingVideo) {
                VideoViewer(attachment: item.chatAttachment, loader: loader, startTime: 0, forceRefresh: false)
            }
        #else
            .sheet(isPresented: $viewingImage) {
                MediaViewer(attachment: item.chatAttachment, loader: loader)
            }
            .sheet(isPresented: $viewingVideo) {
                VideoViewer(attachment: item.chatAttachment, loader: loader, startTime: 0, forceRefresh: false)
            }
        #endif
    }

    private var closeRow: some View {
        HStack {
            Spacer(minLength: 0)
            Button {
                dismiss()
            } label: {
                MaxIcon.close.view(size: MaxIcon.renderedSize)
                    .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
            }
            .buttonStyle(MaxIconButtonStyle.quiet)
            .accessibilityLabel(Text(localized("Close", table: "Shared")))
            .accessibilityIdentifier("library-detail-close")
        }
        .padding(.top, 6)
    }

    private var preview: some View {
        Button {
            if item.isVideo {
                viewingVideo = true
            } else if item.kind == .media {
                viewingImage = true
            }
        } label: {
            ZStack {
                MaxTheme.ColorToken.surfaceMuted.color
                if let picture {
                    Image(decorative: picture, scale: 1)
                        .resizable()
                        .scaledToFill()
                } else {
                    VStack(spacing: 8) {
                        (item.isVideo ? MaxIcon.video : attachmentGlyph(item.attachmentKind))
                            .view(size: MaxIcon.renderedSize)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        if item.kind != .media {
                            MaxTheme.verbatim(item.name, style: .caption, color: .textSecondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .padding(.horizontal, 16)
                        }
                    }
                }
                if item.isVideo {
                    MaxIcon.play.view(size: 22)
                        .foregroundStyle(Color.white)
                        .frame(width: 56, height: 56)
                        .background(
                            Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                            in: Circle()
                        )
                }
            }
            .aspectRatio(4 / 3, contentMode: .fit)
            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(item.kind != .media)
        .accessibilityLabel(Text(verbatim: item.name))
        .accessibilityIdentifier("library-detail-preview")
    }

    private var actions: some View {
        VStack(spacing: 10) {
            if let conversationID = item.conversationID {
                Button {
                    onOpenConversation(conversationID)
                    dismiss()
                } label: {
                    actionLabel(icon: .chat, title: localized("Go to chat", table: "Library"))
                }
                .buttonStyle(MaxPrimaryCapsuleStyle())
                .accessibilityIdentifier("library-detail-go-chat")
            }
        }
        .padding(.top, 20)
    }

    private func actionLabel(icon: MaxIcon, title: LocalizedStringResource) -> some View {
        HStack(spacing: 8) {
            icon.view(size: 18)
            Text(title)
        }
        .frame(maxWidth: .infinity)
    }

    private func loadPreview() async {
        picture = nil
        if item.isVideo {
            picture = await loader.cachedVideoPoster(id: item.id)
        } else if item.kind == .media {
            picture = await loader.thumbnail(id: item.id, maxPixelSize: 1024)
        }
    }
}
