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
/// iPhone: the photo library out of process (no permission), the
/// camera (permission asked, denial explained with a way to
/// Settings), and the file importer. Mac: the file importer, a drop
/// on the composer, and a pasted file or image.
struct AttachmentPickerHost<Content: View>: View {
    /// Whether attaching is possible now; drops and pastes are
    /// refused while it is not, as the hidden plus menu is.
    let isEnabled: Bool
    /// How many more files may be picked, for the photo picker's cap.
    let remainingCount: Int
    let onPicked: ([PickedAttachment]) -> Void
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
                    matching: .images
                )
                .onChange(of: photoItems) { _, items in
                    loadPhotos(items)
                }
                .sheet(isPresented: $isShowingCamera) {
                    CameraPicker { data in
                        isShowingCamera = false
                        if let data {
                            onPicked([
                                PickedAttachment(name: "Photo.jpg", data: Self.capped(data))
                            ])
                        }
                    }
                    .ignoresSafeArea()
                }
                .alert(
                    Text(localized("Camera access is off. Turn it on in Settings.")),
                    isPresented: $isCameraDenied
                ) {
                    Button(String(localized: "Open Settings", bundle: .module)) {
                        if let url = URL(string: UIApplication.openSettingsURLString) {
                            openURL(url)
                        }
                    }
                    Button(String(localized: "Cancel", bundle: .module), role: .cancel) {}
                }
            #else
                .dropDestination(for: URL.self, isTargeted: $isDropTargeted) { urls, _ in
                    // Only files on disk: a dropped web link is not an
                    // attachment and must not be read as one.
                    let files = urls.filter(\.isFileURL)
                    guard isEnabled, !files.isEmpty else { return false }
                    pickFiles(files)
                    return true
                }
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
    /// converts, PDF, and the text suffixes the engine accepts.
    private static var fileTypes: [UTType] {
        var types: [UTType] = [.jpeg, .png, .pdf, .plainText, .commaSeparatedText, .json]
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
        case .choosePhoto:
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

        /// Loads the picked photos' bytes, at most the remaining
        /// count. The name keeps the picture's own extension, so
        /// preparation sees the format the library held (HEIC
        /// included) and converts it. A photo that cannot be loaded,
        /// or one past the read cap, is picked with the empty marker
        /// preparation rejects, so its chip fails visibly instead of
        /// vanishing or passing truncated.
        private func loadPhotos(_ items: [PhotosPickerItem]) {
            let items = Array(items.prefix(max(0, remainingCount)))
            guard !items.isEmpty else {
                photoItems = []
                return
            }
            photoItems = []
            Task { @MainActor in
                var picked: [PickedAttachment] = []
                for item in items {
                    let pathExtension =
                        item.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg"
                    let loaded = try? await item.loadTransferable(type: Data.self)
                    picked.append(
                        PickedAttachment(
                            name: "Photo.\(pathExtension)",
                            data: Self.capped(loaded ?? Data())
                        )
                    )
                }
                if !picked.isEmpty {
                    onPicked(picked)
                }
            }
        }
    #endif

    /// Reads picked, dropped or pasted files off the main actor, at
    /// most the remaining count and only files on disk, each capped
    /// just past the size limit (see `readCap`).
    private func pickFiles(_ urls: [URL]) {
        let urls = Array(urls.filter(\.isFileURL).prefix(max(0, remainingCount)))
        guard !urls.isEmpty else { return }
        Task { @MainActor in
            let picked = await Task.detached(priority: .userInitiated) {
                urls.map { Self.readFile($0) }
            }.value
            onPicked(picked)
        }
    }

    /// One file's bytes under the security scope the importer or the
    /// drop granted. A file that cannot be read, or one past the
    /// read cap, comes back with empty data — the marker
    /// preparation rejects — so its chip fails visibly instead of
    /// vanishing, and truncated bytes never pass as a smaller valid
    /// file. A genuinely empty file takes the same path and is
    /// rejected the same way.
    private nonisolated static func readFile(_ url: URL) -> PickedAttachment {
        let name = url.lastPathComponent
        let scoped = url.startAccessingSecurityScopedResource()
        defer {
            if scoped { url.stopAccessingSecurityScopedResource() }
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
                onPicked([PickedAttachment(name: "Pasted image.png", data: Self.capped(data))])
            } else if let data = pasteboard.data(forType: .tiff) {
                onPicked([PickedAttachment(name: "Pasted image.tiff", data: Self.capped(data))])
            }
        }
    #endif
}

#if os(iOS)
    /// The system camera, reporting the taken photo's JPEG bytes, or
    /// nil on cancel. Preparation downscales and strips metadata, so
    /// the bytes keep their quality here.
    private struct CameraPicker: UIViewControllerRepresentable {
        let onFinish: (Data?) -> Void

        func makeCoordinator() -> Coordinator {
            Coordinator(onFinish: onFinish)
        }

        func makeUIViewController(context: Context) -> UIImagePickerController {
            let picker = UIImagePickerController()
            picker.sourceType =
                UIImagePickerController.isSourceTypeAvailable(.camera) ? .camera : .photoLibrary
            picker.delegate = context.coordinator
            return picker
        }

        func updateUIViewController(_ picker: UIImagePickerController, context: Context) {
            context.coordinator.onFinish = onFinish
        }

        final class Coordinator: NSObject, UIImagePickerControllerDelegate,
            UINavigationControllerDelegate
        {
            var onFinish: (Data?) -> Void

            init(onFinish: @escaping (Data?) -> Void) {
                self.onFinish = onFinish
            }

            func imagePickerController(
                _ picker: UIImagePickerController,
                didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
            ) {
                let image = info[.originalImage] as? UIImage
                onFinish(image?.jpegData(compressionQuality: 0.95))
            }

            func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
                onFinish(nil)
            }
        }
    }
#endif
