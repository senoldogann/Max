import AVFoundation
import Foundation

/// Video preparation (task 574 patch B), split from
/// `AttachmentPreparation.swift` for the file-size rule: the export
/// that strips a clip's metadata, and the poster frame the chip and
/// the bubble share.

/// A video is exported to a temp file with its metadata dropped,
/// so a clip never carries the owner's location into the upload —
/// the video counterpart of the image re-encode. Passthrough first
/// when it can be the answer (see `videoExportPlan`), so an
/// ordinary clip keeps its exact picture and sound; every export
/// is then checked for location metadata and metadata tracks, and
/// one that kept either is re-encoded down the quality ladder. A
/// source over the limit is re-encoded before it is refused. A
/// clip whose location survives every export is refused rather
/// than uploaded. The engine sniffs the result again.
func prepareVideo(
    _ picked: PickedAttachment, name: String, limits: AttachmentPreparationLimits
) async -> Result<PreparedAttachment, AttachmentPreparationFailure> {
    guard let resolved = videoSource(picked, name: name) else {
        return .failure(.unreadable)
    }
    let source = resolved.source
    defer {
        if let scratch = resolved.scratch {
            try? FileManager.default.removeItem(at: scratch)
        }
    }
    let scoped = source.startAccessingSecurityScopedResource()
    defer {
        if scoped { source.stopAccessingSecurityScopedResource() }
    }
    // An engine that publishes no video ceiling or no video media
    // types does not take video (limits without video fields).
    guard limits.videoMaxBytes > 0, !limits.videoMediaTypes.isEmpty else {
        return .failure(.unsupported)
    }
    guard let sourceSize = fileByteSize(source), sourceSize > 0 else {
        return .failure(.unreadable)
    }
    let asset = AVURLAsset(url: source)
    let videoTracks: [AVAssetTrack]
    let metadataTracks: [AVAssetTrack]
    do {
        videoTracks = try await asset.loadTracks(withMediaType: .video)
        metadataTracks = try await asset.loadTracks(withMediaType: .metadata)
    } catch {
        // Tracks that cannot be read cannot be checked for a
        // metadata track either: refuse, never guess.
        return .failure(.unreadable)
    }
    guard let track = videoTracks.first else { return .failure(.unsupported) }
    let dimensions = await videoDimensions(track)
    // The container comes from the `ftyp` brand bytes, never the
    // name; a clip with a metadata track never passes through.
    let plan = videoExportPlan(
        sourceSize: sourceSize, limitBytes: limits.videoMaxBytes,
        brandContentType: videoBrandContentType(
            sourceURL: source, fileSize: sourceSize
        ),
        hasMetadataTrack: !metadataTracks.isEmpty,
        acceptedMediaTypes: Set(limits.videoMediaTypes.map { $0.lowercased() })
    )
    let attempts = await compatibleVideoAttempts(plan, asset: asset)
    guard !attempts.isEmpty else { return .failure(.unsupported) }
    return await exportFirstFittingVideo(
        asset: asset, attempts: attempts, name: name,
        dimensions: dimensions, limits: limits
    )
}

/// The source on disk: the picked URL as it is, or the bytes a
/// picker already read, written out so the export reads a file
/// either way. Only the written copy (`scratch`) is ours to delete.
private func videoSource(
    _ picked: PickedAttachment, name: String
) -> (source: URL, scratch: URL?)? {
    if let sourceURL = picked.sourceURL {
        return (sourceURL, nil)
    }
    guard !picked.data.isEmpty else { return nil }
    let url = attachmentTempURL(
        pathExtension: (name as NSString).pathExtension.lowercased()
    )
    do {
        try picked.data.write(to: url, options: .atomic)
    } catch {
        return nil
    }
    return (url, url)
}

/// The attempts in order until one exports within the limit with
/// no location metadata left; each refused export's file goes.
private func exportFirstFittingVideo(
    asset: AVURLAsset, attempts: [VideoExportAttempt], name: String,
    dimensions: (width: Int?, height: Int?),
    limits: AttachmentPreparationLimits
) async -> Result<PreparedAttachment, AttachmentPreparationFailure> {
    var sawTooLarge = false
    for attempt in attempts {
        guard !Task.isCancelled else { return .failure(.unreadable) }
        let output = attachmentTempURL(pathExtension: attempt.pathExtension)
        do {
            try await exportVideo(
                asset, attempt: attempt, to: output, limitBytes: limits.videoMaxBytes
            )
        } catch {
            // The export was stopped at the cap, not after writing
            // a whole oversized file (task 646).
            if let failure = error as? AttachmentPreparationFailure,
                case .tooLarge = failure
            {
                sawTooLarge = true
            }
            try? FileManager.default.removeItem(at: output)
            continue
        }
        guard let size = fileByteSize(output), size > 0 else {
            try? FileManager.default.removeItem(at: output)
            continue
        }
        // Fail closed: an export that kept location metadata or a
        // metadata track, or whose metadata cannot be read back, is
        // never uploaded; the next rung re-encodes instead.
        guard await !clipCarriesLocationMetadata(output) else {
            try? FileManager.default.removeItem(at: output)
            continue
        }
        guard size <= limits.videoMaxBytes else {
            sawTooLarge = true
            try? FileManager.default.removeItem(at: output)
            continue
        }
        let poster = await videoPosterImage(url: output, maxPixelSize: 256)
        return .success(PreparedAttachment(
            name: videoName(base: name, pathExtension: attempt.pathExtension),
            kind: .video, data: Data(), contentType: attempt.contentType,
            width: dimensions.width, height: dimensions.height,
            previewData: poster.flatMap { jpegData($0, quality: 0.7) },
            fileURL: output, fileByteSize: size
        ))
    }
    return .failure(
        sawTooLarge ? .tooLarge(limitBytes: limits.videoMaxBytes) : .unreadable
    )
}

/// One way to export a clip: the preset, and the file it writes.
private struct VideoExportAttempt {
    var preset: String
    var fileType: AVFileType
    var contentType: String
    var pathExtension: String
}

/// The planned exports the asset can actually perform: the
/// re-encode rungs as planned, passthrough only when the export
/// session calls it compatible with this asset and container.
private func compatibleVideoAttempts(
    _ plan: [VideoExportPlanAttempt], asset: AVURLAsset
) async -> [VideoExportAttempt] {
    var attempts: [VideoExportAttempt] = []
    for planned in plan {
        let attempt = VideoExportAttempt(
            preset: planned.kind.presetName,
            fileType: planned.contentType == "video/quicktime" ? .mov : .mp4,
            contentType: planned.contentType,
            pathExtension: planned.pathExtension
        )
        if planned.kind == .passthrough,
            !(await AVAssetExportSession.compatibility(
                ofExportPreset: attempt.preset, with: asset,
                outputFileType: attempt.fileType
            ))
        {
            continue
        }
        attempts.append(attempt)
    }
    return attempts
}

/// The export session across the cancellation handler, which needs
/// a Sendable capture to cancel the export with the task, and
/// whether the size watcher stopped it at the cap.
private final class VideoExportBox: @unchecked Sendable {
    let session: AVAssetExportSession
    private let lock = NSLock()
    private var stoppedAtCap = false

    init(_ session: AVAssetExportSession) { self.session = session }

    var capExceeded: Bool {
        lock.lock()
        defer { lock.unlock() }
        return stoppedAtCap
    }

    func cancelAtCap() {
        lock.lock()
        stoppedAtCap = true
        lock.unlock()
        session.cancelExport()
    }
}

/// One export with no metadata carried over: an empty metadata set
/// and the sharing filter, which drops location and the other
/// identifying items. Cancelling the task cancels the export. The
/// output is watched while it grows and the export is cancelled
/// the moment it passes `limitBytes` (task 646), throwing
/// `tooLarge` so the ladder's next rung is tried, instead of
/// writing a whole oversized file and refusing it after.
private func exportVideo(
    _ asset: AVURLAsset, attempt: VideoExportAttempt, to output: URL, limitBytes: Int
) async throws {
    guard let session = AVAssetExportSession(asset: asset, presetName: attempt.preset)
    else { throw AttachmentPreparationFailure.unreadable }
    session.metadata = []
    session.metadataItemFilter = .forSharing()
    session.shouldOptimizeForNetworkUse = true
    let box = VideoExportBox(session)
    let watcher = Task {
        var cap = ByteCapState(limit: limitBytes)
        while !Task.isCancelled {
            try? await Task.sleep(for: .milliseconds(100))
            guard !Task.isCancelled else { break }
            if cap.observe(total: fileByteSize(output) ?? 0) {
                box.cancelAtCap()
                break
            }
        }
    }
    defer { watcher.cancel() }
    do {
        try await withTaskCancellationHandler {
            try await box.session.export(to: output, as: attempt.fileType)
        } onCancel: {
            box.session.cancelExport()
        }
    } catch {
        if box.capExceeded {
            throw AttachmentPreparationFailure.tooLarge(limitBytes: limitBytes)
        }
        throw error
    }
    if box.capExceeded {
        throw AttachmentPreparationFailure.tooLarge(limitBytes: limitBytes)
    }
}

/// A clip's display size, its track transform applied, for the
/// sent bubble's aspect; nil when the track declares none.
private func videoDimensions(
    _ track: AVAssetTrack
) async -> (width: Int?, height: Int?) {
    let size = (try? await track.load(.naturalSize)) ?? .zero
    let transform = (try? await track.load(.preferredTransform)) ?? .identity
    let oriented = size.applying(transform)
    func pixels(_ value: CGFloat) -> Int? {
        value == 0 ? nil : Int(abs(value).rounded())
    }
    return (pixels(oriented.width), pixels(oriented.height))
}

/// One poster frame of a clip on disk, at most `maxPixelSize` on
/// its longest side, drawn off the main actor by the generator.
/// The composer's chip and the bubble's poster share it; a clip
/// with no drawable frame is nil, never an error.
func videoPosterImage(url: URL, maxPixelSize: Int) async -> CGImage? {
    let asset = AVURLAsset(url: url)
    let generator = AVAssetImageGenerator(asset: asset)
    generator.appliesPreferredTrackTransform = true
    generator.maximumSize = CGSize(width: maxPixelSize, height: maxPixelSize)
    generator.requestedTimeToleranceBefore = .positiveInfinity
    generator.requestedTimeToleranceAfter = .positiveInfinity
    let duration = (try? await asset.load(.duration)).map(CMTimeGetSeconds) ?? 0
    let seconds = duration.isFinite && duration > 0 ? min(0.5, duration / 2) : 0
    let time = CMTime(seconds: seconds, preferredTimescale: 600)
    return (try? await generator.image(at: time))?.image
}

/// A temp file for one attachment, named by a fresh id alone —
/// never by anything the picked file was called.
func attachmentTempURL(pathExtension: String) -> URL {
    FileManager.default.temporaryDirectory.appendingPathComponent(
        "max-attachment-\(UUID().uuidString).\(pathExtension)"
    )
}

/// One file's size, or nil when it cannot be read.
private func fileByteSize(_ url: URL) -> Int? {
    (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize
}

/// The picked name with the exported file's extension, since the
/// bytes are that container now whatever was picked.
private func videoName(base name: String, pathExtension: String) -> String {
    let base = (name as NSString).deletingPathExtension
    return (base.isEmpty ? "Video" : base) + "." + pathExtension
}

