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

/// How a pending attachment draws (task 803): picture or video poster
/// is a square tile; anything else is a file line.
enum ComposerAttachmentLayout: Equatable, Sendable {
    case tile
    case line

    static func of(_ kind: AttachmentKind) -> ComposerAttachmentLayout {
        kind == .image || kind == .video ? .tile : .line
    }
}

/// Pending attachments above the field: tiles, then one line per file.
struct AttachmentChips: View {
    let attachments: [PendingAttachment]
    let onRemove: (UUID) -> Void
    let onRetry: (UUID) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            let tiles = attachments.filter { ComposerAttachmentLayout.of($0.kind) == .tile }
            let lines = attachments.filter { ComposerAttachmentLayout.of($0.kind) == .line }
            if !tiles.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(Array(tiles.enumerated()), id: \.element.id) { index, item in
                            chip(item, index: index)
                        }
                    }
                    .padding(.vertical, 2)
                }
                .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
            }
            ForEach(Array(lines.enumerated()), id: \.element.id) { index, item in
                chip(item, index: index)
            }
        }
    }

    private func chip(_ attachment: PendingAttachment, index: Int) -> some View {
        AttachmentChip(attachment: attachment, index: index,
            onRemove: { onRemove(attachment.id) }, onRetry: { onRetry(attachment.id) })
    }
}

/// One pending attachment (task 803): an image or video poster is a
/// square tile (88 pt iPhone, 96 pt Mac) with a close circle; a file is
/// one line of glyph, name, size and remove. Uploading shows a thin
/// progress bar; a failure shows its reason and "Try again". On the Mac
/// the focused attachment answers Delete, and the close circle is full
/// only while hovered or focused.
private struct AttachmentChip: View {
    let attachment: PendingAttachment
    /// The place among its own kind, for the accessibility identifier.
    let index: Int
    let onRemove: () -> Void
    let onRetry: () -> Void

    @State private var thumbnail: CGImage?
    @State private var announcedFailure = false
    @State private var hovering = false
    @State private var showingPreview = false
    @FocusState private var focused: Bool

    private var layout: ComposerAttachmentLayout { .of(attachment.kind) }

    @ViewBuilder
    var body: some View {
        Group { if layout == .tile { tileBody } else { lineBody } }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier(layout == .tile
            ? "composer-attachment-tile-\(index)" : "composer-attachment-file-\(index)")
        #if os(macOS)
            .focusable()
            .focused($focused)
            .onHover { hovering = $0 }
            .onKeyPress(.delete) { onRemove(); return .handled }
        #endif
        // The preview bytes land during preparation, after the chip
        // first shows: their arrival, not only the chip, starts a load.
        .task(id: "\(attachment.id)|\(attachment.previewData?.count ?? 0)") {
            await loadThumbnail()
        }
        .onAppear { announceFailureIfNeeded() }
        .onChange(of: attachment.state) { _, _ in announceFailureIfNeeded() }
    }

    private var isFailed: Bool { attachment.failureMessage != nil }

    /// The tile, its close circle, and a failure under it. A tap opens
    /// the preview large; only preview bytes exist before the send.
    private var tileBody: some View {
        VStack(alignment: .leading, spacing: 4) {
            ZStack(alignment: .topTrailing) {
                Button {
                    if thumbnail != nil { showingPreview = true }
                } label: { tile }
                    .buttonStyle(.plain)
                    .accessibilityLabel(Text(verbatim: spokenLabel))
                    .accessibilityValue(Text(verbatim: spokenValue))
                closeButton
            }
            if isFailed { statusLine; retryButton }
        }
        .frame(width: tileSide, alignment: .leading)
        #if os(iOS)
            .fullScreenCover(isPresented: $showingPreview) { preview }
        #else
            .sheet(isPresented: $showingPreview) { preview }
        #endif
    }

    /// One file line: glyph, middle-truncated name, size, remove.
    private var lineBody: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 8) {
                attachmentGlyph(attachment.kind).view(size: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color).accessibilityHidden(true)
                Text(verbatim: attachment.name)
                    .font(MaxTheme.TextStyle.rowSubtitle.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .lineLimit(1).truncationMode(.middle)
                    .accessibilityLabel(Text(verbatim: spokenLabel))
                    .accessibilityValue(Text(verbatim: spokenValue))
                caption(attachmentSizeText(attachment.byteSize))
                Spacer(minLength: 0)
                if isFailed { retryButton }
                removeButton
            }
            if attachment.state != .ready { statusLine }
            if case .uploading(let progress) = attachment.state {
                ProgressView(value: min(max(progress, 0), 1)).progressViewStyle(.linear)
                    .tint(MaxTheme.ColorToken.textSecondary.color)
            }
        }
    }

    /// The tile's close circle: 24 pt dark disc, 44 pt iPhone target;
    /// dim on the Mac until hovered or focused, with a pointer cursor.
    private var closeButton: some View {
        Button(action: onRemove) {
            MaxIcon.close.view(size: 12)
                .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                .frame(width: 24, height: 24)
                .background(
                    Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle()
                ).padding(6)
                .frame(width: controlHeight, height: controlHeight, alignment: .topTrailing)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .opacity(closeOpacity)
        .maxPointerCursor()
        .accessibilityLabel(Text(localized("Remove attachment", table: "Chat")))
        .accessibilityIdentifier("chat-attachment-remove")
    }

    private var closeOpacity: Double {
        #if os(macOS)
            hovering || focused ? 1 : 0.4
        #else
            1
        #endif
    }

    /// The preview large on black, with a close circle; the Mac sheet
    /// also closes with `Esc`, as the picture viewer does.
    private var preview: some View {
        ZStack(alignment: .topTrailing) {
            Color.black.ignoresSafeArea()
            if let thumbnail {
                Image(decorative: thumbnail, scale: 1).resizable().scaledToFit()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityLabel(Text(verbatim: spokenLabel))
            }
            Button { showingPreview = false } label: {
                MaxIcon.close.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .frame(width: 36, height: 36)
                    .background(Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle())
                    .padding(12).contentShape(Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Close", table: "Shared")))
        }
        #if os(macOS)
            .frame(minWidth: 480, idealWidth: 720, minHeight: 360, idealHeight: 560)
        #endif
    }

    /// The tile's side: 88 pt on the iPhone, 96 pt on the Mac.
    private var tileSide: CGFloat {
        #if os(macOS)
            96
        #else
            88
        #endif
    }

    /// The picture slot: image or video poster, aspect-filled into the
    /// square; the kind's glyph until decoded. Posters keep a play badge.
    private var tile: some View {
        RoundedRectangle(cornerRadius: 16, style: .continuous)
            .fill(MaxTheme.ColorToken.surface.color)
            .overlay {
                if let thumbnail {
                    Image(decorative: thumbnail, scale: 1).resizable().scaledToFill()
                } else {
                    attachmentGlyph(attachment.kind).view(size: 28)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                }
            }
            .overlay(alignment: .bottomTrailing) {
                if attachment.kind == .video, thumbnail != nil {
                    MaxIcon.play.view(size: 12)
                        .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                        .frame(width: 18, height: 18)
                        .background(
                            Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle()
                        ).padding(3)
                }
            }
            .overlay(alignment: .bottom) { uploadBar }
            .frame(width: tileSide, height: tileSide)
            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1) }
            .accessibilityHidden(true)
    }

    /// Thin upload bar along the tile's bottom; preparing is indeterminate.
    @ViewBuilder
    private var uploadBar: some View {
        if attachment.state == .preparing || attachment.isUploading {
            ProgressView(value: uploadFraction).progressViewStyle(.linear).tint(.white)
                .padding(.horizontal, 8).padding(.bottom, 6)
        }
    }

    private var uploadFraction: Double? {
        if case .uploading(let progress) = attachment.state { return min(max(progress, 0), 1) }
        return nil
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
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityIdentifier("chat-attachment-retry")
    }

    private var removeButton: some View {
        Button(action: onRemove) {
            MaxIcon.close.view(size: 16)
                .frame(width: controlHeight, height: controlHeight)
        }
        .buttonStyle(MaxIconButtonStyle.quiet)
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

    /// Decodes the preview bytes off the main actor at tile size. The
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
            attachmentDecodedImage(data, maxPixelSize: 288)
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
