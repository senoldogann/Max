import Foundation
import MaxKitShare
import Observation
import SwiftUI
import UniformTypeIdentifiers
#if os(iOS)
    import UIKit
#else
    import AppKit
#endif

/// Max in the share sheet (task 444), one controller for the iPhone and
/// Mac extensions. What another app shares — a link, text, up to five
/// files — is kept in the App Group inbox with the owner's note and
/// where it should go; Max itself sends it when it next opens, so the
/// extension never holds the device token and a share made while the
/// Mac is unreachable is not lost. Nothing is kept until Send is tapped.
/// Adapted from Dot's share sheet (`ios/NextShare/ShareViewController.swift`,
/// Dot 97f095ac), minus its direct send: Max's pairing token is not in a
/// shared keychain group.
#if os(iOS)
    final class ShareViewController: UIViewController {
        override func viewDidLoad() {
            super.viewDidLoad()
            let model = ShareModel(
                items: (extensionContext?.inputItems as? [NSExtensionItem]) ?? [],
                onDone: { [weak self] in
                    self?.extensionContext?.completeRequest(returningItems: nil)
                },
                onCancel: { [weak self] in
                    self?.extensionContext?.cancelRequest(withError: CocoaError(.userCancelled))
                }
            )
            let host = UIHostingController(rootView: ShareSheet(model: model))
            addChild(host)
            host.view.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(host.view)
            NSLayoutConstraint.activate([
                host.view.leadingAnchor.constraint(equalTo: view.leadingAnchor),
                host.view.trailingAnchor.constraint(equalTo: view.trailingAnchor),
                host.view.topAnchor.constraint(equalTo: view.topAnchor),
                host.view.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            ])
            host.didMove(toParent: self)
            Task { await model.read() }
        }
    }
#else
    final class ShareViewController: NSViewController {
        override func loadView() {
            let model = ShareModel(
                items: (extensionContext?.inputItems as? [NSExtensionItem]) ?? [],
                onDone: { [weak self] in
                    self?.extensionContext?.completeRequest(returningItems: nil)
                },
                onCancel: { [weak self] in
                    self?.extensionContext?.cancelRequest(withError: CocoaError(.userCancelled))
                }
            )
            view = NSHostingView(rootView: ShareSheet(model: model))
            Task { await model.read() }
        }
    }
#endif

private struct ShareSheet: View {
    @Bindable var model: ShareModel

    var body: some View {
        ShareSheetView(
            note: $model.note,
            target: $model.target,
            lines: model.lines,
            problem: model.problem,
            isSending: model.isSending,
            isReading: model.isReading,
            canSend: model.canSend,
            onCancel: { model.cancel() },
            onSend: { Task { await model.send() } }
        )
    }
}

@MainActor
@Observable
final class ShareModel {
    var note = ""
    var target: ShareTarget = .newChat
    var problem: String?
    var isSending = false

    private var texts: [String] = []
    private var urls: [String] = []
    private var files: [(file: SharedFile, kept: ShareKeptFile)] = []
    /// Video copies this sheet owns until Send copies them into the inbox.
    private var ownedCopies: [URL] = []
    var isReading = true

    private let items: [NSExtensionItem]
    let onCancel: () -> Void
    private let onDone: () -> Void

    init(items: [NSExtensionItem], onDone: @escaping () -> Void, onCancel: @escaping () -> Void) {
        self.items = items
        self.onDone = onDone
        self.onCancel = onCancel
    }

    /// What the sheet lists as being shared.
    var lines: [String] {
        urls + texts + files.map(\.file.name)
    }

    var canSend: Bool {
        !isReading
            && !SharePayload(
                target: target, note: note, texts: texts, urls: urls,
                files: files.map(\.file)
            ).isEmpty
    }

    /// Reads the shared items in the order shared. A file first: a photo
    /// arrives as a file address too, which is no page to read. A file
    /// maxd cannot take, or one over the per-message limits, is left out
    /// and the sheet says why; the rest can still be sent.
    func read() async {
        guard isReading, lines.isEmpty else { return }
        var admission = ShareAdmission()
        var problems: [String] = []
        for provider in items.flatMap({ $0.attachments ?? [] }) {
            do {
                // A movie first: it also conforms to fileURL, and loading
                // it as one can hand back an address the sandbox cannot
                // read. loadFileRepresentation copies into the container.
                if let fileType = [UTType.movie, UTType.fileURL].first(where: {
                    provider.hasItemConformingToTypeIdentifier($0.identifier)
                }) {
                    let loaded = try await loadFile(provider, typeIdentifier: fileType.identifier)
                    let name = loaded.name
                    guard let kind = loaded.kind else {
                        problems.append(ShareAdmissionRefusal.unsupported.message(fileName: name))
                        continue
                    }
                    guard let kept = loaded.kept else {
                        problems.append(ShareAdmissionRefusal.tooLarge.message(fileName: name))
                        continue
                    }
                    switch kept {
                    case .file(let copy):
                        // Never read into the extension's memory: check
                        // the limits on its size, then keep the copy.
                        try keepVideo(
                            name: name, contentType: loaded.contentType, copy: copy,
                            bytes: loaded.size, admission: &admission, problems: &problems
                        )
                    case .data(let data):
                        try keep(
                            name: name, contentType: loaded.contentType, kind: kind,
                            data: data, admission: &admission, problems: &problems
                        )
                    }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
                    let item = try await provider.loadItem(
                        forTypeIdentifier: UTType.url.identifier
                    )
                    guard let url = item as? URL else { throw CocoaError(.fileReadCorruptFile) }
                    urls.append(url.absoluteString)
                } else if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                    let item = try await provider.loadItem(
                        forTypeIdentifier: UTType.plainText.identifier
                    )
                    guard let text = item as? String else {
                        throw CocoaError(.fileReadCorruptFile)
                    }
                    texts.append(text)
                } else if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
                    let item = try await provider.loadItem(
                        forTypeIdentifier: UTType.image.identifier
                    )
                    guard let data = item as? Data else { throw CocoaError(.fileReadCorruptFile) }
                    try keep(
                        name: "shared-\(files.count + 1).jpg", contentType: "image/jpeg",
                        kind: .image, data: data, admission: &admission, problems: &problems
                    )
                } else {
                    // Anything else maxd cannot take: say so instead of
                    // dropping it silently.
                    problems.append(
                        ShareAdmissionRefusal.unsupported.message(fileName: provider.suggestedName ?? "")
                    )
                }
            } catch {
                problems.append(ShareInbox.keepFailedMessage)
            }
        }
        problem = problems.first
        isReading = false
    }

    /// Converts an image to what the engine takes, checks the limits on
    /// the bytes that will be kept, and keeps the file or records why not.
    private func keep(
        name: String, contentType: String, kind: ShareFileKind, data: Data,
        admission: inout ShareAdmission, problems: inout [String]
    ) throws {
        var name = name
        var contentType = contentType
        var data = data
        if kind == .image {
            let image = try normalizedShareImage(data)
            name = shareImageName(name, isJPEG: image.isJPEG)
            contentType = image.contentType
            data = image.data
        } else if kind == .text, String(data: data, encoding: .utf8) == nil {
            problems.append(ShareAdmissionRefusal.unsupported.message(fileName: name))
            return
        }
        if let refusal = admission.admit(kind: kind, bytes: data.count) {
            problems.append(refusal.message(fileName: name))
            return
        }
        files.append((
            SharedFile(
                name: name, contentType: contentType,
                storedName: "\(files.count)-\(name)"
            ),
            .data(data)
        ))
    }

    /// Checks a video against the limits on its size. `copy` is a
    /// file this sheet owns, made without reading the video's bytes;
    /// Send copies it into the inbox and the copy is dropped with the
    /// sheet. A refused video's copy is dropped at once.
    private func keepVideo(
        name: String, contentType: String, copy: URL, bytes: Int,
        admission: inout ShareAdmission, problems: inout [String]
    ) throws {
        if let refusal = admission.admit(kind: .video, bytes: bytes) {
            try? FileManager.default.removeItem(at: copy)
            problems.append(refusal.message(fileName: name))
            return
        }
        ownedCopies.append(copy)
        files.append((
            SharedFile(
                name: name, contentType: contentType,
                storedName: "\(files.count)-\(name)"
            ),
            .file(copy)
        ))
    }

    /// Closes the sheet without keeping anything, dropping the
    /// video copies this sheet owns.
    func cancel() {
        dropOwnedCopies()
        onCancel()
    }

    private func dropOwnedCopies() {
        for copy in ownedCopies {
            try? FileManager.default.removeItem(at: copy)
        }
        ownedCopies = []
    }

    /// Keeps the share in the App Group inbox and closes the sheet. Max
    /// sends it on its next open; a failure to keep stays on the sheet
    /// with the owner's words intact.
    func send() async {
        guard !isSending else { return }
        isSending = true
        problem = nil
        let payload = SharePayload(
            target: target, note: note, texts: texts, urls: urls,
            files: files.map(\.file)
        )
        do {
            guard let inbox = ShareInbox.inAppGroup() else {
                throw CocoaError(.fileWriteUnknown)
            }
            try inbox.keep(payload, files: files.map(\.kept))
            dropOwnedCopies()
            onDone()
        } catch {
            problem = ShareInbox.keepFailedMessage
            isSending = false
        }
    }
}

/// A shared file read while the system still holds its copy. `data` is
/// nil when the file is one maxd cannot take (`kind` nil) or is over the
/// limit for one message, so it is never read into memory.
private struct LoadedFile {
    let name: String
    let contentType: String
    /// nil when maxd cannot take the file.
    let kind: ShareFileKind?
    let size: Int
    /// The bytes, or for a video a copy this sheet owns; nil when the
    /// file is unsupported or over the sheet's total, so nothing of it
    /// is read or copied.
    let kept: ShareKeptFile?
}

/// Reads a shared file inside the completion handler: the copy the
/// system hands over is deleted when the handler returns, so it cannot
/// be read afterwards. A video is copied to a file of the sheet's own,
/// never read into memory; a file over the sheet's total is neither.
private func loadFile(_ provider: NSItemProvider, typeIdentifier: String) async throws
    -> LoadedFile
{
    try await withCheckedThrowingContinuation { continuation in
        _ = provider.loadFileRepresentation(forTypeIdentifier: typeIdentifier) { url, error in
            do {
                guard let url else {
                    throw error ?? CocoaError(.fileReadUnknown)
                }
                let name = url.lastPathComponent
                let contentType = UTType(filenameExtension: url.pathExtension)?
                    .preferredMIMEType ?? "application/octet-stream"
                let kind = ShareFileKind.of(name: name, contentType: contentType)
                let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                var kept: ShareKeptFile?
                if let kind, size <= ShareAdmission.maxTotalBytes {
                    if kind == .video {
                        let copy = FileManager.default.temporaryDirectory.appending(
                            path: "share-video-\(UUID().uuidString)-\(name)")
                        try FileManager.default.copyItem(at: url, to: copy)
                        kept = .file(copy)
                    } else {
                        kept = .data(try Data(contentsOf: url))
                    }
                }
                continuation.resume(returning: LoadedFile(
                    name: name, contentType: contentType, kind: kind, size: size, kept: kept
                ))
            } catch {
                continuation.resume(throwing: error)
            }
        }
    }
}
