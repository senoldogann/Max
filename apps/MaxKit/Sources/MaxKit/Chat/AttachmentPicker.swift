import SwiftUI
import UniformTypeIdentifiers
#if os(iOS)
    import AVFoundation
    import PhotosUI
    import UIKit
#else
    import AppKit
#endif

/// The composer's attachment pickers, wrapped around the composer so
/// the presentation state lives here and not on the chat screen. The
/// content receives the attach handler for the composer's plus menu;
/// whatever the owner picks comes back as `PickedAttachment` values
/// for the session to prepare and upload.
///
/// iPhone: the photo library out of process (no permission; photos
/// and videos), the camera (photo only, permission asked, denial
/// explained with a way to Settings), and the file importer. Mac:
/// the file importer, a drop on the composer, and a pasted file or
/// image. A picked video is never read into memory: it is copied to
/// a temporary file this app owns and handed over by `sourceURL`,
/// for the session to prepare and upload from disk.
struct AttachmentPickerHost<Content: View>: View {
    /// Whether attaching is possible now; drops and pastes are
    /// refused while it is not, as the hidden plus menu is.
    let isEnabled: Bool
    /// How many more files may be picked, for the photo picker's cap.
    let remainingCount: Int
    /// The chat selection now open; a pick captures it when its load
    /// starts, so a load finishing after a chat switch is dropped by
    /// the session instead of binding to the new chat (task 720).
    let selectionGeneration: UInt64
    let onPicked: ([PickedAttachment], UInt64) -> Void
    @ViewBuilder let content: (@escaping (AttachAction) -> Void) -> Content

    @State private var isShowingFiles = false
    #if os(iOS)
        @State private var isShowingPhotos = false
        @State private var photoItems: [PhotosPickerItem] = []
        @State private var isShowingCamera = false
        @State private var isCameraDenied = false
        @Environment(\.openURL) private var openURL
    #else
        @State private var isDropTargeted = false
    #endif

    /// The most bytes read from one picked file: one MiB past the
    /// 20 MiB message limit. A file past the cap, or one that cannot
    /// be read, is picked with empty data — the marker preparation
    /// rejects — never with truncated bytes, which could pass as a
    /// smaller valid file. The same cap bounds photo, camera and
    /// pasted-image data.
    private nonisolated static var readCap: Int { 21 * 1024 * 1024 }

    /// Picked data under the cap, or the empty marker past it.
    private nonisolated static func capped(_ data: Data) -> Data {
        data.count > readCap ? Data() : data
    }

    var body: some View {
        content { action in handle(action) }
            .fileImporter(
                isPresented: $isShowingFiles,
                allowedContentTypes: Self.fileTypes,
                allowsMultipleSelection: true
            ) { result in
                if case .success(let urls) = result {
                    pickFiles(urls)
                }
            }
            #if os(iOS)
                .photosPicker(
                    isPresented: $isShowingPhotos,
                    selection: $photoItems,
                    maxSelectionCount: max(1, remainingCount),
                    matching: .any(of: [.images, .videos])
                )
                .onChange(of: photoItems) { _, items in
                    loadLibraryItems(items)
                }
                .sheet(isPresented: $isShowingCamera) {
                    CameraPicker { data in
                        isShowingCamera = false
                        if let data {
                            onPicked(
                                [PickedAttachment(name: "Photo.jpg", data: Self.capped(data))],
                                selectionGeneration
                            )
                        }
                    }
                    .ignoresSafeArea()
                }
                .alert(
                    Text(localized("Camera access is off. Turn it on in Settings.", table: "Chat")),
                    isPresented: $isCameraDenied
                ) {
                    Button(String(localized: "Open Settings", table: "Chat", bundle: .module)) {
                        if let url = URL(string: UIApplication.openSettingsURLString) {
                            openURL(url)
                        }
                    }
                    Button(String(localized: "Cancel", table: "Shared", bundle: .module), role: .cancel) {}
                }
            #else
                .dropDestination(
                    for: URL.self,
                    action: { urls, _ in
                        // Only files on disk: a dropped web link is not an
                        // attachment and must not be read as one.
                        let files = urls.filter(\.isFileURL)
                        guard isEnabled, !files.isEmpty else { return false }
                        pickFiles(files)
                        return true
                    },
                    isTargeted: { isDropTargeted = $0 }
                )
                .overlay {
                    if isDropTargeted {
                        RoundedRectangle(cornerRadius: 24, style: .continuous)
                            .stroke(Color.accentColor, lineWidth: 2)
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                }
                .onPasteCommand(of: [.image, .fileURL]) { _ in
                    pasteFromPasteboard()
                }
            #endif
    }

    /// The types the file importer offers: the images preparation
    /// converts, the videos it accepts (MP4 and MOV), PDF, and the
    /// text suffixes the engine accepts.
    private static var fileTypes: [UTType] {
        var types: [UTType] = [
            .jpeg, .png, .mpeg4Movie, .quickTimeMovie, .pdf, .plainText,
            .commaSeparatedText, .json,
        ]
        for pathExtension in ["heic", "heif", "md"] {
            if let type = UTType(filenameExtension: pathExtension) {
                types.append(type)
            }
        }
        return types
    }

    private func handle(_ action: AttachAction) {
        guard isEnabled else { return }
        switch action {
        case .chooseFile:
            isShowingFiles = true
        case .choosePhotoOrVideo:
            #if os(iOS)
                isShowingPhotos = true
            #else
                isShowingFiles = true
            #endif
        case .takePhoto:
            #if os(iOS)
                takePhoto()
            #else
                isShowingFiles = true
            #endif
        }
    }

    #if os(iOS)
        /// Asks for the camera when it has not been asked, opens it
        /// when allowed, and explains a denial with a way to
        /// Settings. A device without a camera gets the same
        /// explanation rather than a dead menu item.
        private func takePhoto() {
            guard UIImagePickerController.isSourceTypeAvailable(.camera) else {
                isCameraDenied = true
                return
            }
            switch AVCaptureDevice.authorizationStatus(for: .video) {
            case .authorized:
                isShowingCamera = true
            case .notDetermined:
                Task { @MainActor in
                    if await AVCaptureDevice.requestAccess(for: .video) {
                        isShowingCamera = true
                    } else {
                        isCameraDenied = true
                    }
                }
            default:
                isCameraDenied = true
            }
        }

        /// Loads the picked library items, at most the remaining
        /// count. A photo's bytes load as before, its name keeping
        /// the picture's own extension so preparation sees the
        /// format the library held (HEIC included) and converts it.
        /// A video loads as a file copy this app owns and is handed
        /// over by `sourceURL` with empty data, so a large video
        /// never sits in memory. An item that cannot be loaded, or
        /// a photo past the read cap, is picked with the empty
        /// marker preparation rejects, so its chip fails visibly
        /// instead of vanishing or passing truncated.
        private func loadLibraryItems(_ items: [PhotosPickerItem]) {
            let items = Array(items.prefix(max(0, remainingCount)))
            guard !items.isEmpty else {
                photoItems = []
                return
            }
            photoItems = []
            let generation = selectionGeneration
            Task { @MainActor in
                var picked: [PickedAttachment] = []
                for item in items {
                    picked.append(await Self.loadLibraryItem(item))
                }
                if !picked.isEmpty {
                    onPicked(picked, generation)
                }
            }
        }

        private nonisolated static func loadLibraryItem(
            _ item: PhotosPickerItem
        ) async -> PickedAttachment {
            // A live photo lists a movie beside its still; the still
            // is what the owner picked, so only an item with no
            // image type at all is a video.
            let types = item.supportedContentTypes
            // The most specific movie type names the container;
            // `public.movie` alone would call every clip MOV, and
            // preparation reads the name's extension for its first
            // export attempt.
            let movieType =
                types.first { $0 == .mpeg4Movie || $0 == .quickTimeMovie }
                ?? types.first { $0.conforms(to: .movie) }
            if !types.contains(where: { $0.conforms(to: .image) }), let movieType {
                let pathExtension = movieType.preferredFilenameExtension ?? "mov"
                let name = "Video.\(pathExtension)"
                let movie = try? await item.loadTransferable(type: PickedMovieFile.self)
                guard let movie else {
                    return PickedAttachment(name: name, data: Data())
                }
                return PickedAttachment(name: name, data: Data(), sourceURL: movie.url)
            }
            let pathExtension =
                item.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg"
            let loaded = try? await item.loadTransferable(type: Data.self)
            return PickedAttachment(
                name: "Photo.\(pathExtension)", data: capped(loaded ?? Data())
            )
        }
    #endif

    /// Reads picked, dropped or pasted files off the main actor, at
    /// most the remaining count and only files on disk, each capped
    /// just past the size limit (see `readCap`); a video is copied
    /// to an owned temporary file instead of being read.
    private func pickFiles(_ urls: [URL]) {
        let urls = Array(urls.filter(\.isFileURL).prefix(max(0, remainingCount)))
        guard !urls.isEmpty else { return }
        let generation = selectionGeneration
        Task { @MainActor in
            let picked = await Task.detached(priority: .userInitiated) {
                urls.map { Self.readFile($0) }
            }.value
            onPicked(picked, generation)
        }
    }

    /// One file under the security scope the importer or the drop
    /// granted. A video is copied to a temporary file this app owns
    /// and handed over by `sourceURL` with empty data: the scope
    /// ends when the picker dismisses, the original may move, and
    /// the bytes are far too large to hold in memory; preparation
    /// checks the copy's size against the video limit. Any other
    /// file's bytes come back capped (see `readCap`). A file that
    /// cannot be read or copied, or one past the read cap, comes
    /// back with empty data and no source — the marker preparation
    /// rejects — so its chip fails visibly instead of vanishing,
    /// and truncated bytes never pass as a smaller valid file. A
    /// genuinely empty file takes the same path and is rejected
    /// the same way.
    private nonisolated static func readFile(_ url: URL) -> PickedAttachment {
        let name = url.lastPathComponent
        let scoped = url.startAccessingSecurityScopedResource()
        defer {
            if scoped { url.stopAccessingSecurityScopedResource() }
        }
        if isVideoFile(url) {
            guard let copy = copyPickedVideoToOwnedTempFile(url, name: name) else {
                return PickedAttachment(name: name, data: Data())
            }
            return PickedAttachment(name: name, data: Data(), sourceURL: copy)
        }
        // A known size past the cap needs no read at all.
        if let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize,
            size > readCap
        {
            return PickedAttachment(name: name, data: Data())
        }
        guard let handle = try? FileHandle(forReadingFrom: url) else {
            return PickedAttachment(name: name, data: Data())
        }
        defer { try? handle.close() }
        var data = Data()
        // One byte past the cap tells "exactly at the cap" from
        // "more than the cap"; more is the empty marker, not a
        // truncation.
        while data.count <= readCap {
            let chunk: Data?
            do {
                chunk = try handle.read(
                    upToCount: min(1024 * 1024, readCap + 1 - data.count)
                )
            } catch {
                return PickedAttachment(name: name, data: Data())
            }
            guard let chunk, !chunk.isEmpty else { break }
            data.append(chunk)
        }
        return PickedAttachment(name: name, data: capped(data))
    }

    /// Whether a file on disk is a video preparation accepts, by
    /// the type its extension names. Preparation sniffs the bytes
    /// again, so a renamed file is rejected there, not trusted here.
    private nonisolated static func isVideoFile(_ url: URL) -> Bool {
        guard let type = UTType(filenameExtension: url.pathExtension) else {
            return false
        }
        return type == .mpeg4Movie || type == .quickTimeMovie
    }

    #if os(macOS)
        /// A pasted file takes the file path; a pasted picture (a
        /// screenshot, a copied image) becomes a picked image. The
        /// pasteboard is read directly, so no item-provider load can
        /// drop the bytes on the floor.
        private func pasteFromPasteboard() {
            guard isEnabled else { return }
            let pasteboard = NSPasteboard.general
            if let urls = pasteboard.readObjects(
                forClasses: [NSURL.self],
                options: [.urlReadingFileURLsOnly: true]
            ) as? [URL], !urls.isEmpty {
                pickFiles(urls)
                return
            }
            if let data = pasteboard.data(forType: .png) {
                onPicked(
                    [PickedAttachment(name: "Pasted image.png", data: Self.capped(data))],
                    selectionGeneration
                )
            } else if let data = pasteboard.data(forType: .tiff) {
                onPicked(
                    [PickedAttachment(name: "Pasted image.tiff", data: Self.capped(data))],
                    selectionGeneration
                )
            }
        }
    #endif
}

#if os(iOS)
    /// A video picked from the library, as a file copy this app
    /// owns: the transferable's received file lives only for the
    /// import, so it is copied out before the picker is gone, and
    /// the bytes never pass through memory.
    private struct PickedMovieFile: Transferable {
        let url: URL

        static var transferRepresentation: some TransferRepresentation {
            FileRepresentation(contentType: .movie) { movie in
                SentTransferredFile(movie.url)
            } importing: { received in
                let name = received.file.lastPathComponent
                guard
                    let copy = copyPickedVideoToOwnedTempFile(
                        received.file, name: name
                    )
                else {
                    throw CocoaError(.fileWriteUnknown)
                }
                return PickedMovieFile(url: copy)
            }
        }
    }
#endif

/// The most bytes a picked video's copy may take (task 646): four
/// times the video ceiling, so a source over the ceiling still gets
/// its re-encode ladder in preparation, but a file of any size is
/// stopped at the cap instead of copied whole into the temporary
/// directory first. Past it the pick fails like a failed copy.
let maxPickedVideoCopyBytes = 4 * 200 * 1024 * 1024

/// Copies `url` into the temporary directory under a unique
/// name keeping its own, streamed under `limitBytes`, and returns
/// the copy, or nil when the copy fails or passes the cap (a
/// partial copy is removed). The copy must outlive preparation's
/// retries, so the session deletes it only when the chip's work
/// is dropped; it sits flat in the temporary directory, not in a
/// directory of its own, so that deletion leaves no empty
/// directory behind.
func copyPickedVideoToOwnedTempFile(
    _ url: URL, name: String, limitBytes: Int = maxPickedVideoCopyBytes
) -> URL? {
    let base = (name as NSString).lastPathComponent
    let copy = FileManager.default.temporaryDirectory
        .appendingPathComponent("max-picked-video-\(UUID().uuidString)-\(base)")
    do {
        try copyFileWithCap(from: url, to: copy, limitBytes: limitBytes)
    } catch {
        try? FileManager.default.removeItem(at: copy)
        return nil
    }
    return copy
}
