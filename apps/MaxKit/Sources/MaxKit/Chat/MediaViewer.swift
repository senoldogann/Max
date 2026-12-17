import SwiftUI
import UniformTypeIdentifiers
#if canImport(Accessibility)
    import Accessibility
#endif
#if os(iOS)
    import Photos
    import UIKit
#endif

/// One image attachment full screen: the picture on black, pinch to
/// zoom, drag to pan, double-tap to toggle, with save and share in a
/// bottom bar over the picture scrim. Presented as a full-screen
/// cover on the iPhone and a sheet on the Mac by `MessageAttachments`.
///
/// The zoom surface is the live viewer's canvas, so a still picture
/// zooms exactly as the live browser and desktop do. The bytes load
/// through the session's `AttachmentLoader`; a failure says so with
/// a way back, never a blank black screen.
struct MediaViewer: View {
    let attachment: ChatAttachment
    let loader: AttachmentLoader?
    /// Library-opened only (task 923): Share/Save recheck first.
    var libraryExport: LibraryViewerExport? = nil

    @Environment(\.dismiss) private var dismiss
    @State private var image: CGImage?
    @State private var data: Data?
    @State private var tempFileURL: URL?
    @State private var failed = false
    @State private var loadAttempt = 0
    @State private var zoom = LiveViewerZoom.fit
    /// The save outcome, said under the picture and announced.
    @State private var caption: String?
    @State private var isSaving = false
    /// Library identity held by this presentation (task 958).
    @State private var presentationToken: UUID?
    #if os(iOS)
        @State private var shareItem: LibraryShareItem?
        /// Captured at sheet show; stale dismissals stay inert.
        @State private var shareSheetCapture: (presentation: UUID?, itemID: String)?
    #else
        @State private var isExporting = false
        /// Identity captured when the save panel was shown.
        @State private var exportPresentation: UUID?
        /// Fresh staged bytes for the save panel (task 923).
        @State private var exportData: Data?
    #endif

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                Color.black
                content(viewSize: proxy.size)
                bars
            }
        }
        .background(Color.black.ignoresSafeArea())
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-media-viewer")
        #if os(iOS)
            .statusBarHidden()
        #else
            .frame(minWidth: 720, minHeight: 560)
        #endif
        .task(id: loadAttempt) { await load() }
        .onAppear {
            if let libraryExport {
                presentationToken = libraryExport.viewerAppeared(known: presentationToken)
            }
        }
        .onDisappear {
            #if os(iOS)
                libraryExport?.viewerDisappeared(shareSheetUp: shareItem != nil)
                guard shareItem == nil else { return }
            #else
                libraryExport?.viewerDisappeared(shareSheetUp: isExporting)
                guard !isExporting else { return }
            #endif
            if let tempFileURL {
                removeAttachmentTempFile(tempFileURL)
            }
            tempFileURL = nil
        }
        #if os(iOS)
            .onChange(of: libraryExport?.shareItem?.id) { _, _ in
                shareItem = libraryExport?.shareItem
                if let shareItem {
                    shareSheetCapture = (presentationToken, shareItem.id)
                }
            }
            .sheet(item: $shareItem) {
                LibraryShareSheet(url: $0.url)
                    .onDisappear {
                        if shareItem == nil || shareItem?.id == shareSheetCapture?.itemID {
                            libraryExport?.shareSheetDismissed(
                                presentation: shareSheetCapture?.presentation)
                        }
                    }
            }
        #else
            .fileExporter(
                isPresented: $isExporting,
                document: (exportData ?? data).map(AttachmentExportDocument.init(data:)),
                contentType: exportContentType,
                defaultFilename: safeAttachmentFileName(
                    name: attachment.name, kind: attachment.kind
                )
            ) { result in
                libraryExport?.shareSheetDismissed(presentation: exportPresentation)
                exportData = nil
                switch result {
                case .success:
                    // The save panel itself was the confirmation.
                    caption = nil
                case .failure(let error)
                where (error as? CocoaError)?.code == .userCancelled:
                    // Cancelling the save panel is not a failure.
                    caption = nil
                case .failure:
                    showCaption(
                        String(localized: "Could not save the photo. Try again.", table: "Chat", bundle: .module)
                    )
                }
            }
        #endif
    }

    @ViewBuilder
    private func content(viewSize: CGSize) -> some View {
        if let image {
            LiveViewerCanvas(
                viewSize: viewSize,
                frameSize: frameSize,
                label: localized("Photo", table: "Chat"),
                zoom: $zoom
            ) {
                Image(decorative: image, scale: 1)
                    .resizable()
                    .scaledToFill()
            }
        } else if failed {
            failureState
        } else {
            ProgressView()
                .tint(MaxTheme.ColorToken.cardText.color)
                .accessibilityLabel(Text(localized("Photo", table: "Chat")))
        }
    }

    /// The picture's pixel size, for the canvas's fit and zoom math;
    /// the wire's size until the bytes land, 4:3 when neither says.
    private var frameSize: CGSize {
        if let image {
            return CGSize(width: image.width, height: image.height)
        }
        if let width = attachment.width, let height = attachment.height, width > 0, height > 0 {
            return CGSize(width: width, height: height)
        }
        return CGSize(width: 1200, height: 900)
    }

    private var failureState: some View {
        VStack(spacing: 12) {
            MaxIcon.image.view(size: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.cardText.color)
            MaxTheme.text(
                localized("This photo could not be loaded. Try again.", table: "Chat"),
                style: .body, color: .cardText
            )
            .multilineTextAlignment(.center)
            Button {
                failed = false
                loadAttempt += 1
            } label: {
                Text(localized("Try again", table: "Shared"))
                    .font(MaxTheme.TextStyle.body.font.weight(.semibold))
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .maxPointerCursor()
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    /// Close at the top left; the caption and the save and share
    /// controls in a bottom bar over the picture scrim, once the
    /// bytes are here to save or share.
    private var bars: some View {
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

    /// Loads the bytes once, decodes off the main actor at viewer
    /// size, and writes the temporary file the share control hands
    /// out. A retry runs the same path with a fresh attempt and
    /// forces a new fetch, so "Try again" never replays the cached
    /// failure it is retrying.
    private func load() async {
        guard image == nil, let loader else {
            if loader == nil { failed = true }
            return
        }
        guard
            let bytes = await loader.bytes(
                id: attachment.id, forceRefresh: loadAttempt > 0
            )
        else {
            if !Task.isCancelled { failed = true }
            return
        }
        // Dismissed while loading: presenting state or writing the
        // share file now would leak it past `onDisappear`.
        guard !Task.isCancelled else { return }
        let decoded = await Task.detached(priority: .userInitiated) {
            attachmentDecodedImage(bytes, maxPixelSize: 4096)
        }.value
        guard !Task.isCancelled else { return }
        guard let decoded else {
            failed = true
            return
        }
        data = bytes
        image = decoded
        // Library Share stages fresh bytes at tap time (923).
        guard libraryExport == nil else { return }
        do {
            tempFileURL = try writeAttachmentTempFile(
                data: bytes, name: attachment.name, kind: attachment.kind
            )
        } catch {
            // No share control without its file; say why instead of
            // quietly dropping the control.
            tempFileURL = nil
            showCaption(
                String(localized: "Could not share the photo. Try again.", table: "Chat", bundle: .module)
            )
        }
    }

    private func save() {
        // Capture at the tap, before the task starts (954).
        let presentation = libraryExport?.presentation
        #if os(iOS)
            Task { await saveToPhotos(presentation: presentation) }
        #else
            if let libraryExport {
                Task { await saveFromLibrary(libraryExport, presentation: presentation) }
            } else { isExporting = true }
        #endif
    }

    /// Refusal (task 923): drop picture and kept bytes.
    private func clearForLibraryRefusal() {
        image = nil
        data = nil
        caption = nil
        if let tempFileURL { removeAttachmentTempFile(tempFileURL) }
        tempFileURL = nil
    }

    #if os(iOS)
        /// Add-only photo library access: Max saves the picture the
        /// owner chose and never reads the library.
        private func saveToPhotos(presentation: UUID?) async {
            if let libraryExport {
                return await saveLibraryToPhotos(libraryExport, presentation: presentation)
            }
            guard let data, let photo = UIImage(data: data), !isSaving else {
                showCaption(
                    String(localized: "Could not save the photo. Try again.", table: "Chat", bundle: .module)
                )
                return
            }
            isSaving = true
            defer { isSaving = false }
            let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
            guard status == .authorized || status == .limited else {
                showCaption(
                    String(localized: "Could not save the photo. Try again.", table: "Chat", bundle: .module)
                )
                return
            }
            do {
                try await PHPhotoLibrary.shared().performChanges {
                    PHAssetChangeRequest.creationRequestForAsset(from: photo)
                }
                showCaption(String(localized: "Saved to Photos", table: "Chat", bundle: .module))
            } catch {
                showCaption(
                    String(localized: "Could not save the photo. Try again.", table: "Chat", bundle: .module)
                )
            }
        }
    #endif

    #if os(iOS)
        /// Library save (task 923): authorize, recheck, save staged.
        private func saveLibraryToPhotos(_ libraryExport: LibraryViewerExport,
                                         presentation: UUID?) async {
            // The tap's identity: a prompt or fetch that lands
            // after a close/reopen saves and says nothing.
            guard !isSaving, libraryExport.isCurrent(presentation) else { return }
            libraryExport.clearCaption()
            isSaving = true
            defer { isSaving = false }
            let outcome = await runLibraryPhotosSave(
                authorize: {
                    let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
                    return status == .authorized || status == .limited
                },
                isCurrent: { libraryExport.isCurrent(presentation) },
                prepare: {
                    await libraryExport.prepareForSave(
                        presentation: presentation,
                        clear: clearForLibraryRefusal, dismiss: { dismiss() })
                },
                save: { url in
                    guard let staged = try? Data(contentsOf: url), let photo = UIImage(data: staged)
                    else { return false }
                    do {
                        try await PHPhotoLibrary.shared().performChanges {
                            PHAssetChangeRequest.creationRequestForAsset(from: photo)
                        }
                        return true
                    } catch { return false }
                })
            guard libraryExport.isCurrent(presentation) else { return }
            switch outcome {
            case .saved: showCaption(String(localized: "Saved to Photos", table: "Chat", bundle: .module))
            case .denied, .failed:
                showCaption(String(localized: "Could not save the photo. Try again.", table: "Chat", bundle: .module))
            case .noLongerCurrent, .unavailable: break // Already said so.
            }
        }
    #endif

    #if os(macOS)
        /// Library save (task 923): panel opens only on fresh bytes.
        private func saveFromLibrary(_ libraryExport: LibraryViewerExport,
                                     presentation: UUID?) async {
            guard let url = await libraryExport.prepareForSave(
                presentation: presentation,
                clear: clearForLibraryRefusal, dismiss: { dismiss() }),
                libraryExport.isCurrent(presentation) else { return }
            libraryExport.clearCaption()
            exportData = try? Data(contentsOf: url)
            if exportData != nil {
                exportPresentation = presentation
                isExporting = true
            }
            else { showCaption(libraryExportUnavailableText) }
        }

        /// The viewer's picture exports as the JPEG its safe name
        /// says; the wire name's extension never decides the type.
        private var exportContentType: UTType { .jpeg }
    #endif

    private func showCaption(_ text: String) {
        caption = text
        AccessibilityNotification.Announcement(text).post()
    }
}

#if os(macOS)
    /// The picture's bytes as a document for the Mac save panel.
    private struct AttachmentExportDocument: FileDocument {
        static var readableContentTypes: [UTType] { [.image] }

        let data: Data

        init(data: Data) {
            self.data = data
        }

        init(configuration: ReadConfiguration) throws {
            data = configuration.file.regularFileContents ?? Data()
        }

        func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
            FileWrapper(regularFileWithContents: data)
        }
    }
#endif
