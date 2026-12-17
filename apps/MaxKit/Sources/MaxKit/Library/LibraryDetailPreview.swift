import SwiftUI

/// The library detail's preview (task 940, split out of
/// LibraryDetail): the item's picture or glyph in a 4:3 card.
/// Media opens the viewer on tap; other kinds are inert and
/// hidden from accessibility, since the name below says it.
struct LibraryDetailPreview: View {
    let item: LibraryEntry
    let picture: CGImage?
    let previewLoaded: Bool
    let onOpenViewer: () -> Void

    @ViewBuilder
    var body: some View {
        if item.kind == .media {
            Button {
                onOpenViewer()
            } label: {
                previewContent
            }
            .buttonStyle(.plain)
            .maxPointerCursor()
            .accessibilityLabel(Text(verbatim: item.name))
            .accessibilityIdentifier("library-detail-preview")
        } else {
            previewContent
                .accessibilityHidden(true)
        }
    }

    private var previewContent: some View {
        ZStack {
            MaxTheme.ColorToken.surfaceMuted.color
            if let picture {
                Image(decorative: picture, scale: 1)
                    .resizable()
                    .scaledToFill()
            } else if item.kind == .media, !previewLoaded {
                ProgressView()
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
                    .background(Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle())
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
}
