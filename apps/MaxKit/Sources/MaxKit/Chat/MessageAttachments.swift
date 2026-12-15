import ImageIO
import SwiftUI
import UniformTypeIdentifiers
#if canImport(Accessibility)
    import Accessibility
#endif
#if os(macOS)
    import AppKit
#else
    import UIKit
#endif

/// Decodes image bytes off the main actor, downsampled to a longest
/// side of `maxPixelSize`. Nil when the bytes are not a picture this
/// build can draw; an animated picture gives its first frame. The
/// dimension guard mirrors `cardThumbnail`: a small file can declare
/// enormous dimensions, and it is refused before decoding.
func attachmentDecodedImage(_ data: Data, maxPixelSize: Int) -> CGImage? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
    if let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil)
        as? [CFString: Any],
        let width = properties[kCGImagePropertyPixelWidth] as? Int,
        let height = properties[kCGImagePropertyPixelHeight] as? Int,
        width > 8192 || height > 8192 || width * height > 40_000_000
    {
        return nil
    }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceThumbnailMaxPixelSize: maxPixelSize,
        kCGImageSourceShouldCacheImmediately: true,
    ]
    return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
}

/// The name attachment bytes travel under outside the app (temp
/// file, share sheet, save panel): the wire name's last component
/// without its extension, plus an extension from the kind, never
/// the wire name — `setup.app` cannot reach the system as something
/// executable. Video and unknown travel as opaque `.bin` data.
func safeAttachmentFileName(name: String, kind: AttachmentKind) -> String {
    let pathExtension: String
    switch kind {
    case .image: pathExtension = "jpg"
    case .pdf: pathExtension = "pdf"
    case .text: pathExtension = "txt"
    case .video, .unknown: pathExtension = "bin"
    }
    let lastComponent = (name as NSString).lastPathComponent
    var base = (lastComponent as NSString).deletingPathExtension
    base = base.trimmingCharacters(in: CharacterSet(charactersIn: ". \t"))
    if base.isEmpty { base = "attachment" }
    return "\(base).\(pathExtension)"
}

/// Writes attachment bytes to a fresh temporary file under their
/// safe name. The caller deletes the file and its directory.
func writeAttachmentTempFile(data: Data, name: String, kind: AttachmentKind) throws -> URL {
    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent("max-attachment-\(UUID().uuidString)", isDirectory: true)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    let url = directory.appendingPathComponent(safeAttachmentFileName(name: name, kind: kind))
    try data.write(to: url, options: .atomic)
    return url
}

/// Removes a temp file from `writeAttachmentTempFile` and its directory.
func removeAttachmentTempFile(_ url: URL) {
    try? FileManager.default.removeItem(at: url.deletingLastPathComponent())
}

/// A message's attachments under its text: images as thumbnails
/// that open the viewer, files as rows that share, open or export.
/// A picture that cannot be had draws a quiet placeholder.
struct MessageAttachments: View {
    let attachments: [ChatAttachment]
    let loader: AttachmentLoader?

    @State private var viewingImage: ChatAttachment?
    #if os(iOS)
        @State private var sharingFile: SharedAttachmentFile?
        /// The shared file, kept past dismissal so it can be deleted.
        @State private var sharedFileURL: URL?
    #else
        /// A kind the Mac must not open waits for the save panel.
        @State private var exportingFile: ExportingAttachmentFile?
    #endif

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(attachments) { attachment in
                if attachment.kind == .image {
                    MessageImageAttachment(attachment: attachment, loader: loader) {
                        viewingImage = attachment
                    }
                } else {
                    MessageFileAttachment(attachment: attachment, loader: loader) { url, data in
                        shareOrOpen(url, data: data, attachment: attachment)
                    }
                }
            }
        }
        #if os(iOS)
            .fullScreenCover(item: $viewingImage) { attachment in
                MediaViewer(attachment: attachment, loader: loader)
            }
            .sheet(item: $sharingFile, onDismiss: removeSharedFile) { file in
                ActivityShareSheet(url: file.url)
            }
        #else
            .sheet(item: $viewingImage) { attachment in
                MediaViewer(attachment: attachment, loader: loader)
            }
            .fileExporter(
                isPresented: Binding(
                    get: { exportingFile != nil }, set: { if !$0 { exportingFile = nil } }
                ),
                document: exportingFile.map { AttachmentFileExportDocument(data: $0.data) },
                contentType: .data, defaultFilename: exportingFile?.name ?? "attachment.bin"
            ) { result in
                exportingFile = nil
                // Cancelling the panel is not a failure; a real one
                // is announced, never silent.
                if case .failure(let error) = result,
                    (error as? CocoaError)?.code != .userCancelled
                {
                    AccessibilityNotification.Announcement(
                        String(localized: "Could not save the file. Try again.", bundle: .module)
                    ).post()
                }
            }
        #endif
    }

    /// A file's tap: the share sheet on the iPhone. On the Mac only
    /// PDF, text and image open in their default app; anything else
    /// is exported through the save panel under its safe `.bin`
    /// name, so a tap can never execute what the wire named.
    private func shareOrOpen(_ url: URL, data: Data, attachment: ChatAttachment) {
        #if os(iOS)
            sharedFileURL = url
            sharingFile = SharedAttachmentFile(url: url)
        #else
            switch attachment.kind {
            case .image, .pdf, .text:
                NSWorkspace.shared.open(url)
            case .video, .unknown:
                removeAttachmentTempFile(url)
                exportingFile = ExportingAttachmentFile(
                    data: data,
                    name: safeAttachmentFileName(name: attachment.name, kind: attachment.kind)
                )
            }
        #endif
    }

    #if os(iOS)
        private func removeSharedFile() {
            if let sharedFileURL {
                removeAttachmentTempFile(sharedFileURL)
            }
            sharedFileURL = nil
        }
    #endif
}

#if os(iOS)
    /// One temporary file waiting for the share sheet.
    private struct SharedAttachmentFile: Identifiable {
        let url: URL
        var id: String { url.path }
    }

    /// The share sheet for one file; dismissing deletes the temp file.
    private struct ActivityShareSheet: UIViewControllerRepresentable {
        let url: URL

        func makeUIViewController(context: Context) -> UIActivityViewController {
            let controller = UIActivityViewController(activityItems: [url], applicationActivities: nil)
            controller.completionWithItemsHandler = { _, _, _, _ in
                removeAttachmentTempFile(url)
            }
            return controller
        }

        func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
    }
#endif

#if os(macOS)
    /// One file waiting for the save panel, under its safe name.
    private struct ExportingAttachmentFile { let data: Data; let name: String }

    /// Attachment bytes as an opaque document for the save panel:
    /// a kind the Mac must not open is saved, never run.
    private struct AttachmentFileExportDocument: FileDocument {
        static var readableContentTypes: [UTType] { [.data] }
        let data: Data
        init(data: Data) { self.data = data }
        init(configuration: ReadConfiguration) throws {
            data = configuration.file.regularFileContents ?? Data()
        }
        func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
            FileWrapper(regularFileWithContents: data)
        }
    }
#endif

/// One image attachment in a bubble: a thumbnail at the design's
/// width, keeping the picture's aspect, placeholder while loading.
private struct MessageImageAttachment: View {
    let attachment: ChatAttachment
    let loader: AttachmentLoader?
    let onTap: () -> Void

    @State private var picture: CGImage?
    @State private var finishedLoading = false

    var body: some View {
        Button(action: onTap) {
            RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                .fill(MaxTheme.ColorToken.surfaceMuted.color)
                .overlay { overlay }
                .frame(width: width, height: height)
                .clipShape(
                    RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                )
                .contentShape(
                    RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(verbatim: spokenLabel))
        .accessibilityIdentifier("chat-message-image")
        .task(id: loadKey) { await load() }
    }

    @ViewBuilder
    private var overlay: some View {
        if let picture {
            Image(decorative: picture, scale: 1)
                .resizable()
                .scaledToFill()
        } else {
            VStack(spacing: 8) {
                if finishedLoading {
                    MaxIcon.image.view(size: MaxIcon.renderedSize)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                } else {
                    ProgressView()
                }
                if !attachment.name.isEmpty {
                    Text(verbatim: attachment.name)
                        .font(MaxTheme.TextStyle.caption.font)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .padding(.horizontal, 12)
                }
            }
            .accessibilityHidden(true)
        }
    }

    private var width: CGFloat {
        #if os(macOS)
            240
        #else
            160
        #endif
    }

    /// The picture's aspect from the wire, clamped; 4:3 until it says.
    private var height: CGFloat {
        let aspect: CGFloat
        if let pixelWidth = attachment.width, let pixelHeight = attachment.height,
            pixelWidth > 0, pixelHeight > 0
        {
            aspect = min(max(CGFloat(pixelWidth) / CGFloat(pixelHeight), 0.6), 2.4)
        } else {
            aspect = 4 / 3
        }
        return width / aspect
    }

    private var spokenLabel: String {
        let photo = String(localized: "Photo", bundle: .module)
        return attachment.name.isEmpty ? photo : "\(photo), \(attachment.name)"
    }

    /// Reloads when the attachment or the engine's capability changes.
    private var loadKey: String {
        "\(attachment.id)|\(loader?.isAvailable == true)"
    }

    private func load() async {
        picture = nil
        finishedLoading = false
        guard let loader else {
            finishedLoading = true
            return
        }
        // 512 px covers the widest thumbnail at every display scale.
        picture = await loader.thumbnail(id: attachment.id, maxPixelSize: 512)
        finishedLoading = true
    }
}

/// One file attachment in a bubble: glyph, name and size in a row.
/// The tap fetches the bytes for the share sheet, the default app
/// or the save panel; a failure is announced, never silent.
private struct MessageFileAttachment: View {
    let attachment: ChatAttachment
    let loader: AttachmentLoader?
    let onFileReady: (URL, Data) -> Void

    @State private var isLoading = false

    var body: some View {
        Button {
            Task { await open() }
        } label: {
            HStack(spacing: 12) {
                attachmentGlyph(attachment.kind).view(size: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: 40, height: 40)
                    .background(
                        MaxTheme.ColorToken.surface.color,
                        in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                    )
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: attachment.name)
                        .font(MaxTheme.TextStyle.rowSubtitle.font)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text(verbatim: attachmentSizeText(attachment.byteSize))
                        .font(MaxTheme.TextStyle.caption.font)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                }
                Spacer(minLength: 8)
                if isLoading {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    MaxIcon.disclosure.view(size: 16)
                        .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                }
            }
            .padding(10)
            .frame(maxWidth: 320, alignment: .leading)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 16, style: .continuous)
            )
            .contentShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
        .buttonStyle(.plain)
        .disabled(isLoading)
        .accessibilityLabel(Text(verbatim: spokenLabel))
        .accessibilityIdentifier("chat-message-file")
    }

    private var spokenLabel: String {
        let open = String(localized: "Open file", bundle: .module)
        return "\(attachment.name), \(attachmentSizeText(attachment.byteSize)), \(open)"
    }

    private func open() async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        guard let loader, let data = await loader.bytes(id: attachment.id) else {
            announceFailure()
            return
        }
        // Gone by now: writing would leak the temporary file.
        guard !Task.isCancelled else { return }
        guard let url = try? writeAttachmentTempFile(
            data: data, name: attachment.name, kind: attachment.kind
        ) else {
            announceFailure()
            return
        }
        guard !Task.isCancelled else {
            removeAttachmentTempFile(url)
            return
        }
        onFileReady(url, data)
    }

    private func announceFailure() {
        guard !Task.isCancelled else { return }
        let text = String(localized: "Could not open the file. Try again.", bundle: .module)
        AccessibilityNotification.Announcement(text).post()
    }
}
