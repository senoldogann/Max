import Foundation
import Observation

/// How one export preparation ended (task 893): staged and
/// ready; refused (gone/unpaired/offline — detail closes with
/// the inline error); or unavailable (busy, in use, cancelled,
/// local staging failure — detail stays open with a caption).
enum LibraryExportOutcome {
    case staged(URL)
    case refused
    case unavailable
}

/// One item's export file for Share, Save to Photos or Show
/// in Finder (task 893). Every `prepare()` rechecks with the
/// engine first — fresh fetch, never cache or earlier stage —
/// so a deleted/pre-unpair item or offline engine is refused
/// instead of exported from kept bytes.
@MainActor
@Observable
final class LibraryExportPreparer {
    /// True while a recheck and staging are in flight.
    private(set) var isPreparing = false
    /// The staged temp file, once a recheck passed.
    private(set) var stagedURL: URL?

    private let item: LibraryEntry
    private let loader: AttachmentLoader
    private var videoLease: VideoFileLease?

    init(item: LibraryEntry, loader: AttachmentLoader) {
        self.item = item
        self.loader = loader
    }

    /// The item as a temp file, rechecked on every call; the
    /// previous stage is discarded first, never reused.
    func prepare() async -> LibraryExportOutcome {
        guard !isPreparing else { return .unavailable }
        discard()
        if item.isVideo, loader.isVideoInUse(id: item.id) {
            return .unavailable
        }
        isPreparing = true
        defer { isPreparing = false }
        var lease: VideoFileLease?
        do {
            let url: URL
            if item.isVideo {
                guard let video = await loader.freshVideoFile(id: item.id, name: item.name)
                else { throw LibraryExportError.refused }
                lease = video
                url = try linkAttachmentTempFile(
                    source: video.url, name: item.name, kind: item.attachmentKind
                )
            } else {
                guard let data = await loader.freshBytes(id: item.id)
                else { throw LibraryExportError.refused }
                url = try writeAttachmentTempFile(
                    data: data, name: item.name, kind: item.attachmentKind
                )
            }
            guard !Task.isCancelled else {
                removeAttachmentTempFile(url)
                lease?.release()
                return .unavailable
            }
            videoLease = lease
            stagedURL = url
            return .staged(url)
        } catch LibraryExportError.refused {
            lease?.release()
            discard()
            loader.revoke(id: item.id)
            return .refused
        } catch {
            // Local staging failure is not deletion: stay open.
            lease?.release()
            discard()
            return .unavailable
        }
    }

    /// Drops the stage and lease, as on close or refusal.
    func discard() {
        if let stagedURL { removeAttachmentTempFile(stagedURL) }
        stagedURL = nil
        videoLease?.release()
        videoLease = nil
    }
}

private enum LibraryExportError: Error {
    case refused
}

/// How one Save to Photos ended (task 893 review).
enum LibraryPhotosSaveOutcome {
    case saved
    /// Photos access was not granted; nothing was fetched.
    case denied
    /// The detail closed or moved on while the system prompt was
    /// up; nothing was fetched.
    case noLongerCurrent
    /// The export recheck refused or could not stage; it already
    /// said so (inline error or caption).
    case unavailable
    case failed
}

/// Save to Photos in the only safe order (task 893 review):
/// Photos authorization first, then the same detail/item still
/// current, then the fresh export fetch right before the save.
/// Staging first would hold kept bytes across the system prompt,
/// and a deletion or unpair during it could still be saved.
@MainActor
func runLibraryPhotosSave(
    authorize: () async -> Bool,
    isCurrent: () -> Bool,
    prepare: () async -> URL?,
    save: (URL) async -> Bool
) async -> LibraryPhotosSaveOutcome {
    guard await authorize() else { return .denied }
    guard isCurrent() else { return .noLongerCurrent }
    guard let url = await prepare() else { return .unavailable }
    guard isCurrent() else { return .noLongerCurrent }
    return await save(url) ? .saved : .failed
}
