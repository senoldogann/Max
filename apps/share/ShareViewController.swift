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
            onCancel: model.onCancel,
            onSend: { Task { await model.send() } }
        )
    }
}

/// The most files one share keeps, matching the engine's per-message
/// attachment limit (`docs/composer-attachments.md`).
private let maxFiles = 5

@MainActor
@Observable
final class ShareModel {
    var note = ""
    var target: ShareTarget = .newChat
    var problem: String?
    var isSending = false

    private var texts: [String] = []
    private var urls: [String] = []
    private var files: [(file: SharedFile, data: Data)] = []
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
    /// arrives as a file address too, which is no page to read. An item
    /// that cannot be read is left out and the sheet says so.
    func read() async {
        guard isReading, lines.isEmpty else { return }
        var unread = 0
        for provider in items.flatMap({ $0.attachments ?? [] }) {
            do {
                // A movie first: it also conforms to fileURL, and loading
                // it as one can hand back an address the sandbox cannot
                // read. loadFileRepresentation copies into the container.
                if let fileType = [UTType.movie, UTType.fileURL].first(where: {
                    provider.hasItemConformingToTypeIdentifier($0.identifier)
                }) {
                    guard files.count < maxFiles else { unread += 1; continue }
                    let loaded = try await loadFile(provider, typeIdentifier: fileType.identifier)
                    let name = loaded.name
                    let data = loaded.data
                    files.append((
                        SharedFile(
                            name: name,
                            contentType: UTType(filenameExtension: loaded.pathExtension)?
                                .preferredMIMEType ?? "application/octet-stream",
                            storedName: "\(files.count)-\(name)"
                        ),
                        data
                    ))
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
                } else if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier),
                    files.count < maxFiles
                {
                    let item = try await provider.loadItem(
                        forTypeIdentifier: UTType.image.identifier
                    )
                    guard let data = item as? Data else { throw CocoaError(.fileReadCorruptFile) }
                    files.append((
                        SharedFile(
                            name: "shared-\(files.count + 1).jpg",
                            contentType: "image/jpeg",
                            storedName: "\(files.count)-shared.jpg"
                        ),
                        data
                    ))
                }
            } catch {
                unread += 1
            }
        }
        if unread > 0 {
            problem = ShareInbox.keepFailedMessage
        }
        isReading = false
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
            try inbox.keep(payload, fileData: files.map(\.data))
            onDone()
        } catch {
            problem = ShareInbox.keepFailedMessage
            isSending = false
        }
    }
}

/// A shared file read while the system still holds its copy.
private struct LoadedFile {
    let name: String
    let pathExtension: String
    let data: Data
}

/// Reads a shared file inside the completion handler: the copy the system
/// hands over is deleted when the handler returns, so it cannot be read
/// afterwards. A file over 20 MB is refused before it is read into memory.
private func loadFile(_ provider: NSItemProvider, typeIdentifier: String) async throws
    -> LoadedFile
{
    try await withCheckedThrowingContinuation { continuation in
        _ = provider.loadFileRepresentation(forTypeIdentifier: typeIdentifier) { url, error in
            do {
                guard let url else {
                    throw error ?? CocoaError(.fileReadUnknown)
                }
                let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                guard size <= 20 * 1024 * 1024 else {
                    throw CocoaError(.fileReadTooLarge)
                }
                continuation.resume(returning: LoadedFile(
                    name: url.lastPathComponent,
                    pathExtension: url.pathExtension,
                    data: try Data(contentsOf: url)
                ))
            } catch {
                continuation.resume(throwing: error)
            }
        }
    }
}
