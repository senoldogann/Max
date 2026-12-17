import SwiftUI

extension LibraryEntry {
    /// Whether the item is a video, from the wire's content type:
    /// the listing's kind only separates media from files.
    var isVideo: Bool { contentType.hasPrefix("video/") }

    /// The attachment kind the chat viewers and the temp-file
    /// helpers speak, mapped from the content type. Anything this
    /// build does not preview travels as an unknown kind, so its
    /// safe name is opaque data, never an executable.
    var attachmentKind: AttachmentKind {
        if contentType.hasPrefix("image/") { return .image }
        if isVideo { return .video }
        if contentType == "application/pdf" { return .pdf }
        if contentType.hasPrefix("text/") { return .text }
        return .unknown(contentType)
    }

    /// The item as the chat attachment the existing viewers take.
    /// The listing carries no dimensions, so the viewer fits from
    /// the decoded picture itself.
    var chatAttachment: ChatAttachment {
        ChatAttachment(
            id: id, kind: attachmentKind, name: name, byteSize: size,
            width: nil, height: nil
        )
    }

    /// The caption facts under the name: type, size, who sent it
    /// and the time, as the row and the detail both show them.
    var captionText: String {
        let type = (name as NSString).pathExtension.uppercased()
        let size = Int64(size).formatted(.byteCount(style: .file))
        let time = activityRowTimeText(createdAt, calendar: .current, locale: .current)
        return [type, size, whoText, time].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// The detail's metadata row (task 871); empty, no row shows.
    var metadataText: String {
        var parts: [String] = []
        if let width, let height { parts.append("\(width) × \(height)") }
        if let durationSeconds {
            let total = Int(durationSeconds.rounded())
            parts.append(String(format: "%d:%02d", total / 60, total % 60))
        }
        if let chatTitle, !chatTitle.isEmpty { parts.append(chatTitle) }
        return parts.joined(separator: " · ")
    }

    /// Who sent it, as the row caption and the grid pill name it;
    /// empty for a source this build does not know.
    var whoText: String {
        switch source {
        case .you:
            return String(localized: localized("You", table: "Chat"))
        case .max:
            return "Max"
        case .web:
            return "Web"
        case .unknown:
            return ""
        }
    }
}

/// One media cell: the picture square-cropped, a play badge on a
/// video, and the small pill naming who sent it, so the filter is
/// not the only place the source shows. A video's poster is drawn
/// only from a clip already downloaded; the grid never downloads a
/// clip for its tile, so an unplayed video keeps the glyph.
struct LibraryMediaCell: View {
    let item: LibraryEntry
    let loader: AttachmentLoader
    /// The who pill shows only under the All filter; a chosen
    /// filter chip already names the source.
    let showWho: Bool
    let onTap: () -> Void

    @State private var picture: CGImage?
    @State private var finishedLoading = false

    var body: some View {
        Button(action: onTap) {
            ZStack {
                MaxTheme.ColorToken.surfaceMuted.color
                if let picture {
                    Image(decorative: picture, scale: 1)
                        .resizable()
                        .scaledToFill()
                } else if finishedLoading {
                    (item.isVideo ? MaxIcon.video : MaxIcon.image)
                        .view(size: MaxIcon.renderedSize)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                } else {
                    ProgressView()
                        .controlSize(.small)
                }
                if item.isVideo {
                    playBadge
                }
                whoPill
            }
            .aspectRatio(1, contentMode: .fit)
            .clipped()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityLabel(Text(verbatim: spokenLabel))
        .accessibilityIdentifier("library-media-cell")
        .task(id: "\(item.id)|\(loader.isAvailable)") { await load() }
    }

    private var playBadge: some View {
        MaxIcon.play.view(size: 16)
            .foregroundStyle(Color.white)
            .frame(width: 38, height: 38)
            .background(
                Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                in: Circle()
            )
            .accessibilityHidden(true)
    }

    @ViewBuilder
    private var whoPill: some View {
        if showWho, !item.whoText.isEmpty {
            VStack {
                Spacer(minLength: 0)
                HStack {
                    Text(verbatim: item.whoText)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(Color.white)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(
                            Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                            in: Capsule()
                        )
                    Spacer(minLength: 0)
                }
            }
            .padding(6)
            .accessibilityHidden(true)
        }
    }

    private var spokenLabel: String {
        var parts = [item.name]
        if showWho, !item.whoText.isEmpty { parts.append(item.whoText) }
        if item.isVideo {
            parts.append(String(localized: "Video", table: "Chat", bundle: .module))
        }
        return parts.joined(separator: ", ")
    }

    private func load() async {
        picture = nil
        finishedLoading = false
        if item.isVideo {
            picture = await loader.cachedVideoPoster(id: item.id)
        } else {
            picture = await loader.thumbnail(
                id: item.id, maxPixelSize: 512, preferEngineThumbnail: true
            )
        }
        finishedLoading = true
    }
}
