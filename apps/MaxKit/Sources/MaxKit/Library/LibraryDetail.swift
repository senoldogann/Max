import SwiftUI
#if canImport(Accessibility)
    import Accessibility
#endif
#if os(iOS)
    import Photos
    import UIKit
#else
    import AppKit
#endif

/// One library item's detail (task 863): preview, name, and
/// caption facts, with the actions — Go to chat, Share, and Save
/// to Photos (iPhone media) or Show in Finder (Mac) — pinned in
/// a bottom bar, visible and hittable the moment the detail
/// opens, with no second tap or scroll (task 904). The preview
/// opens the viewer. Every export rechecks with the engine first
/// (task 893); refusal revokes preview, closes detail, and
/// the library shows the inline error.
struct LibraryDetail: View {
    let item: LibraryEntry
    let loader: AttachmentLoader
    let onOpenConversation: (String) -> Void
    let onExportRefused: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var exporter: LibraryExportPreparer
    /// The viewers' export route (task 923), stable across renders.
    @State private var viewerExport: LibraryViewerExport
    @State private var picture: CGImage?
    @State private var viewingImage = false
    @State private var viewingVideo = false
    @State private var isSaving = false
    @State private var caption: String?
    @State private var previewLoaded = false
    /// Viewer export refused (task 923); refusal runs on close.
    @State private var viewerExportRefused = false
    /// True once the detail itself is gone (late preparations
    /// then clean up instead of leaking).
    @State private var isGone = false
    #if os(iOS)
        @State private var isSharing = false
    #else
        @State private var shareAnchor: NSView?
    #endif

    init(
        item: LibraryEntry, loader: AttachmentLoader,
        onOpenConversation: @escaping (String) -> Void,
        onExportRefused: @escaping () -> Void
    ) {
        self.item = item
        self.loader = loader
        self.onOpenConversation = onOpenConversation
        self.onExportRefused = onExportRefused
        let exporter = LibraryExportPreparer(item: item, loader: loader)
        _exporter = State(initialValue: exporter)
        _viewerExport = State(initialValue: LibraryViewerExport(exporter: exporter) {})
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                closeRow
                preview
                MaxTheme.verbatim(item.name, style: .rowTitle)
                    .padding(.top, 16)
                MaxTheme.verbatim(item.captionText, style: .caption, color: .textSecondary)
                    .padding(.top, 3)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(MaxTheme.ColorToken.background.color)
        .safeAreaInset(edge: .bottom, spacing: 0) { actionBar }
        .accessibilityIdentifier("library-detail")
        #if os(macOS)
            .frame(minWidth: 420, minHeight: 520)
        #endif
        .task(id: "\(item.id)|\(loader.isAvailable)") { await loadPreview() }
        .onAppear { viewerExport.onRefused = { viewerExportRefused = true } }
        .onDisappear {
            // Presenting the viewer or the share sheet also fires
            // this; only a real close cleans up.
            #if os(iOS)
                guard !viewingImage, !viewingVideo, !isSharing else { return }
            #else
                guard !viewingImage, !viewingVideo else { return }
            #endif
            isGone = true
            exporter.discard()
        }
        .onChange(of: viewingImage) { _, viewing in
            if !viewing { refuseAfterViewerClosed() }
        }
        .onChange(of: viewingVideo) { _, viewing in
            if !viewing, !viewerExportRefused { Task { await loadPreview() } }
            if !viewing { refuseAfterViewerClosed() }
        }
        .onChange(of: viewerExportRefused) { _, refused in
            // Also when refused after the viewer closed by hand.
            if refused, !viewingImage, !viewingVideo { refuseAfterViewerClosed() }
        }
        #if os(iOS)
            .fullScreenCover(isPresented: $viewingImage) {
                MediaViewer(attachment: item.chatAttachment, loader: loader, libraryExport: viewerExport)
            }
            .fullScreenCover(isPresented: $viewingVideo) {
                VideoViewer(attachment: item.chatAttachment, loader: loader, startTime: 0, forceRefresh: false, libraryExport: viewerExport)
            }
            .sheet(isPresented: $isSharing) {
                if let stagedURL = exporter.stagedURL { LibraryShareSheet(url: stagedURL) }
            }
        #else
            .sheet(isPresented: $viewingImage) {
                MediaViewer(attachment: item.chatAttachment, loader: loader, libraryExport: viewerExport)
            }
            .sheet(isPresented: $viewingVideo) {
                VideoViewer(attachment: item.chatAttachment, loader: loader, startTime: 0, forceRefresh: false, libraryExport: viewerExport)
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

    @ViewBuilder
    private var preview: some View {
        if item.kind == .media {
            Button {
                if item.isVideo {
                    viewingVideo = true
                } else {
                    viewingImage = true
                }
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

    /// The pinned bottom bar (task 904): the export outcome, said
    /// where the action was tapped, over the actions themselves.
    /// It never scrolls away, so one tap on a library photo shows
    /// Save and Share at once on both platforms.
    private var actionBar: some View {
        VStack(spacing: 8) {
            if let caption {
                MaxTheme.verbatim(caption, style: .caption, color: .textSecondary)
                    .multilineTextAlignment(.center)
            }
            actions
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, 12)
        .padding(.bottom, 12)
        .frame(maxWidth: .infinity)
        .background(MaxTheme.ColorToken.background.color)
        .overlay(alignment: .top) {
            Rectangle()
                .fill(MaxTheme.ColorToken.separator.color)
                .frame(height: 1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("library-detail-actions")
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
            HStack(spacing: 10) {
                shareButton
                #if os(iOS)
                    if item.kind == .media {
                        saveButton
                    }
                #else
                    showInFinderButton
                #endif
            }
        }
    }

    private func actionLabel(icon: MaxIcon, title: LocalizedStringResource, isRunning: Bool = false) -> some View {
        HStack(spacing: 8) {
            if isRunning {
                ProgressView()
                    .controlSize(.small)
            } else {
                icon.view(size: 18)
            }
            Text(title)
        }
        .frame(maxWidth: .infinity)
    }

    private var shareButton: some View {
        Button {
            Task { await share() }
        } label: {
            actionLabel(icon: .share, title: localized("Share", table: "Chat"), isRunning: exporter.isPreparing)
        }
        .buttonStyle(MaxSecondaryCapsuleStyle())
        .disabled(exporter.isPreparing || isSaving)
        .accessibilityIdentifier("library-detail-share")
        #if os(macOS)
            .background { LibraryShareAnchor { shareAnchor = $0 } }
        #endif
    }

    #if os(iOS)
        private var saveButton: some View {
            Button {
                Task { await saveToPhotos() }
            } label: {
                actionLabel(icon: .download, title: localized("Save to Photos", table: "Chat"), isRunning: exporter.isPreparing || isSaving)
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .disabled(exporter.isPreparing || isSaving)
            .accessibilityIdentifier("library-detail-save-photos")
        }
    #else
        private var showInFinderButton: some View {
            Button {
                Task { await showInFinder() }
            } label: {
                actionLabel(icon: .externalLink, title: localized("Show in Finder", table: "Shared"), isRunning: exporter.isPreparing)
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .disabled(exporter.isPreparing)
            .accessibilityIdentifier("library-detail-show-finder")
        }
    #endif

    private func refuseAfterViewerClosed() {
        guard viewerExportRefused else { return }
        viewerExportRefused = false
        refuseExport()
    }

    private func loadPreview() async {
        guard loader.isAvailable else {
            picture = nil
            previewLoaded = true
            return
        }
        if item.isVideo {
            picture = await loader.cachedVideoPoster(id: item.id)
        } else if item.kind == .media {
            picture = await loader.thumbnail(id: item.id, maxPixelSize: 1024)
        }
        previewLoaded = true
    }

    /// One action's export file, rechecked (task 893); refusal
    /// closes with the inline error, late finish cleans up.
    private func exportFile() async -> URL? {
        let outcome = await exporter.prepare()
        guard !isGone else {
            exporter.discard()
            return nil
        }
        switch outcome {
        case .staged(let url):
            return url
        case .refused:
            refuseExport()
            return nil
        case .unavailable:
            showCaption(libraryExportUnavailableText)
            return nil
        }
    }

    /// Gone/unpaired/unreachable: drop preview, stage, cache;
    /// close and let the library say so inline.
    private func refuseExport() {
        picture = nil
        exporter.discard()
        loader.revoke(id: item.id)
        onExportRefused()
        dismiss()
    }

    private func share() async {
        guard let url = await exportFile(), !isGone else { return }
        #if os(iOS)
            isSharing = true
        #else
            guard let shareAnchor else { return }
            NSSharingServicePicker(items: [url])
                .show(relativeTo: shareAnchor.bounds, of: shareAnchor, preferredEdge: .minY)
        #endif
    }

    #if os(iOS)
        private func saveToPhotos() async {
            guard !isSaving, !isGone else { return }
            isSaving = true
            defer { isSaving = false }
            // Authorization first, then this detail still current,
            // then the fresh fetch right before the save (893).
            let outcome = await runLibraryPhotosSave(
                authorize: {
                    let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
                    return status == .authorized || status == .limited
                },
                isCurrent: { !isGone },
                prepare: { await exportFile() },
                save: { url in await performPhotosSave(url) }
            )
            switch outcome {
            case .saved:
                showCaption(String(localized: "Saved to Photos", table: "Chat", bundle: .module))
            case .denied, .failed:
                showCaption(saveFailureText)
            case .noLongerCurrent, .unavailable:
                break
            }
        }

        private func performPhotosSave(_ url: URL) async -> Bool {
            let photo = item.isVideo ? nil : (try? Data(contentsOf: url)).flatMap(UIImage.init(data:))
            guard item.isVideo || photo != nil else { return false }
            let isVideo = item.isVideo
            do {
                try await PHPhotoLibrary.shared().performChanges {
                    if isVideo {
                        PHAssetChangeRequest.creationRequestForAssetFromVideo(atFileURL: url)
                    } else if let photo {
                        PHAssetChangeRequest.creationRequestForAsset(from: photo)
                    }
                }
                return true
            } catch {
                return false
            }
        }

        private var saveFailureText: String {
            String(localized: "Could not save it. Try again.", table: "Library", bundle: .module)
        }
    #else
        private func showInFinder() async {
            guard let url = await exportFile(), !isGone else { return }
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    #endif

    private func showCaption(_ text: String) {
        caption = text
        AccessibilityNotification.Announcement(text).post()
    }
}

#if os(macOS)
    struct LibraryShareAnchor: NSViewRepresentable {
        let onMake: (NSView) -> Void

        func makeNSView(context: Context) -> NSView {
            let view = NSView()
            onMake(view)
            return view
        }

        func updateNSView(_ view: NSView, context: Context) {}
    }
#endif

#if os(iOS)
    /// The share sheet; the presenter owns and deletes the temp file.
    struct LibraryShareSheet: UIViewControllerRepresentable {
        let url: URL

        func makeUIViewController(context: Context) -> UIActivityViewController {
            UIActivityViewController(activityItems: [url], applicationActivities: nil)
        }

        func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
    }
#endif
