import SwiftUI
#if canImport(Accessibility)
    import Accessibility
#endif

/// A byte count in the owner's locale and units, for chips and file
/// rows: "2.4 MB", never a raw number of bytes.
func attachmentSizeText(_ byteSize: Int) -> String {
    Int64(byteSize).formatted(.byteCount(style: .file))
}

/// The glyph a file attachment draws where it has no picture.
func attachmentGlyph(_ kind: AttachmentKind) -> MaxIcon {
    switch kind {
    case .image: return .image
    case .pdf, .text: return .fileText
    case .video: return .video
    case .unknown: return .paperclip
    }
}

/// The pending attachments above the composer's field: one chip per
/// picked file, scrolling sideways inside the composer surface so a
/// full set of five never pushes the field off the screen.
struct AttachmentChips: View {
    let attachments: [PendingAttachment]
    let onRemove: (UUID) -> Void
    let onRetry: (UUID) -> Void

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(attachments) { attachment in
                    AttachmentChip(
                        attachment: attachment,
                        onRemove: { onRemove(attachment.id) },
                        onRetry: { onRetry(attachment.id) }
                    )
                }
            }
            .padding(.vertical, 2)
        }
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
    }
}

/// One pending attachment: a 40 pt thumbnail for an image, or a glyph,
/// the name and the size for a file. Uploading shows a progress bar;
/// a failure shows its reason and "Try again" beside the remove
/// button, so nothing picked is lost silently.
private struct AttachmentChip: View {
    let attachment: PendingAttachment
    let onRemove: () -> Void
    let onRetry: () -> Void

    @State private var thumbnail: CGImage?
    @State private var announcedFailure = false

    var body: some View {
        HStack(spacing: 8) {
            tile
            info
            if isFailed {
                retryButton
            }
            removeButton
        }
        .padding(.leading, 6)
        .padding(.trailing, 2)
        .padding(.vertical, 6)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-attachment-chip")
        // The preview bytes land during preparation, after the chip
        // first shows: their arrival, not only the chip, starts a load.
        .task(id: "\(attachment.id)|\(attachment.previewData?.count ?? 0)") {
            await loadThumbnail()
        }
        .onAppear { announceFailureIfNeeded() }
        .onChange(of: attachment.state) { _, _ in announceFailureIfNeeded() }
    }

    private var isFailed: Bool {
        if case .failed = attachment.state { return true }
        return false
    }

    /// The picture slot: the picked image, or a video's poster,
    /// once decoded off the main actor; the kind's glyph on
    /// `surface` until then and for files. A video's poster keeps
    /// a play badge, so it never reads as a still photo.
    private var tile: some View {
        RoundedRectangle(cornerRadius: 10, style: .continuous)
            .fill(MaxTheme.ColorToken.surface.color)
            .overlay {
                if let thumbnail {
                    Image(decorative: thumbnail, scale: 1)
                        .resizable()
                        .scaledToFill()
                } else {
                    attachmentGlyph(attachment.kind).view(size: 20)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                }
            }
            .overlay(alignment: .bottomTrailing) {
                if attachment.kind == .video, thumbnail != nil {
                    MaxIcon.play.view(size: 12)
                        .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                        .frame(width: 18, height: 18)
                        .background(
                            Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                            in: Circle()
                        )
                        .padding(3)
                }
            }
            .frame(width: 40, height: 40)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .accessibilityHidden(true)
    }

    /// Name over status, spoken as one element: "report.pdf, 2.4 MB,
    /// uploading", with the percentage as the value. The buttons stay
    /// their own elements after it, in visual order.
    private var info: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: attachment.name)
                .font(MaxTheme.TextStyle.rowSubtitle.font)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .lineLimit(1)
                .truncationMode(.middle)
            statusLine
            if case .uploading(let progress) = attachment.state {
                ProgressView(value: min(max(progress, 0), 1))
                    .progressViewStyle(.linear)
                    .tint(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: 120)
            }
        }
        .frame(maxWidth: 160, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: spokenLabel))
        .accessibilityValue(Text(verbatim: spokenValue))
    }

    @ViewBuilder
    private var statusLine: some View {
        switch attachment.state {
        case .preparing:
            // Not "Uploading" yet: the bytes are still being
            // prepared on this device.
            HStack(spacing: 6) {
                ProgressView()
                    .controlSize(.small)
                caption(String(localized: "Attachment", table: "Chat", bundle: .module))
            }
        case .uploading(let progress):
            caption(
                "\(String(localized: "Uploading", table: "Chat", bundle: .module)) · \(percentText(progress))"
            )
        case .ready:
            caption(attachmentSizeText(attachment.byteSize))
        case .failed(let message):
            Text(verbatim: message)
                .font(MaxTheme.TextStyle.caption.font)
                .foregroundStyle(MaxTheme.ColorToken.destructiveText.color)
                .lineLimit(2)
        }
    }

    private func caption(_ text: String) -> some View {
        Text(verbatim: text)
            .font(MaxTheme.TextStyle.caption.font)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .lineLimit(1)
    }

    private func percentText(_ progress: Double) -> String {
        "\(Int((min(max(progress, 0), 1) * 100).rounded()))%"
    }

    private var spokenLabel: String {
        var parts = [attachment.name, attachmentSizeText(attachment.byteSize)]
        if attachment.kind == .video {
            parts.insert(String(localized: "Video", table: "Chat", bundle: .module), at: 1)
        }
        switch attachment.state {
        case .preparing:
            parts.append(String(localized: "Attachment", table: "Chat", bundle: .module))
        case .uploading:
            parts.append(String(localized: "Uploading", table: "Chat", bundle: .module))
        case .ready:
            break
        case .failed(let message):
            parts.append(message)
        }
        return parts.joined(separator: ", ")
    }

    private var spokenValue: String {
        if case .uploading(let progress) = attachment.state {
            return percentText(progress)
        }
        return ""
    }

    private var retryButton: some View {
        Button(action: onRetry) {
            Text(localized("Try again", table: "Shared"))
                .font(MaxTheme.TextStyle.caption.font.weight(.semibold))
                .foregroundStyle(MaxTheme.ColorToken.link.color)
                .padding(.horizontal, 6)
                .frame(minHeight: controlHeight)
                .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .accessibilityIdentifier("chat-attachment-retry")
    }

    private var removeButton: some View {
        Button(action: onRemove) {
            MaxIcon.close.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: controlHeight, height: controlHeight)
                .contentShape(Circle())
        }
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text(localized("Remove attachment", table: "Chat")))
        .accessibilityIdentifier("chat-attachment-remove")
    }

    /// A 44 pt target on the iPhone; the Mac keeps standard control
    /// sizes (docs/design.md).
    private var controlHeight: CGFloat {
        #if os(macOS)
            28
        #else
            MaxTheme.Spacing.minTouchTarget
        #endif
    }

    /// Decodes the preview bytes off the main actor at chip size. The
    /// bytes may be the picked original (HEIC included) or the
    /// prepared JPEG; ImageIO reads both. The current thumbnail
    /// stays up while its replacement decodes, so the preview
    /// landing during preparation does not flicker through the
    /// glyph.
    private func loadThumbnail() async {
        // An image's preview, or a video's poster frame: preparation
        // hands both over as small JPEG bytes in `previewData`.
        guard attachment.kind == .image || attachment.kind == .video,
            let data = attachment.previewData
        else {
            thumbnail = nil
            return
        }
        let decoded = await Task.detached(priority: .userInitiated) {
            attachmentDecodedImage(data, maxPixelSize: 120)
        }.value
        guard !Task.isCancelled, let decoded else { return }
        thumbnail = decoded
    }

    /// A failure is announced once, when it happens or when a chip
    /// that already failed first shows; scrolling it back into view
    /// does not repeat it.
    private func announceFailureIfNeeded() {
        guard case .failed(let message) = attachment.state else {
            // A retry that fails again is a new failure to announce.
            announcedFailure = false
            return
        }
        guard !announcedFailure else { return }
        announcedFailure = true
        AccessibilityNotification.Announcement(message).post()
    }
}
