import Foundation

/// The name attachment bytes travel under outside the app (temp
/// file, share sheet, save panel): the wire name's last component
/// without its extension, plus an extension from the kind, never
/// the wire name — `setup.app` cannot reach the system as something
/// executable. A video keeps an MP4 or MOV extension (MP4 when the
/// wire name has neither) so players and share targets recognise
/// it; an unknown kind travels as opaque `.bin` data.
func safeAttachmentFileName(name: String, kind: AttachmentKind) -> String {
    let pathExtension: String
    switch kind {
    case .image: pathExtension = "jpg"
    case .pdf: pathExtension = "pdf"
    case .text: pathExtension = "txt"
    case .video:
        let wireExtension = (name as NSString).pathExtension.lowercased()
        pathExtension = ["mp4", "mov", "m4v"].contains(wireExtension) ? wireExtension : "mp4"
    case .unknown: pathExtension = "bin"
    }
    let lastComponent = (name as NSString).lastPathComponent
    var base = (lastComponent as NSString).deletingPathExtension
    base = base.trimmingCharacters(in: CharacterSet(charactersIn: ". \t"))
    if base.isEmpty { base = "attachment" }
    return "\(base).\(pathExtension)"
}

/// A fresh temporary directory for one attachment file, so the
/// file can carry its safe name without colliding. The caller
/// deletes the directory with the file (`removeAttachmentTempFile`).
private func makeAttachmentTempDirectory() throws -> URL {
    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent("max-attachment-\(UUID().uuidString)", isDirectory: true)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    return directory
}

/// Writes attachment bytes to a fresh temporary file under their
/// safe name. The caller deletes the file and its directory; a
/// failed write leaves no empty directory behind.
func writeAttachmentTempFile(data: Data, name: String, kind: AttachmentKind) throws -> URL {
    let directory = try makeAttachmentTempDirectory()
    let url = directory.appendingPathComponent(safeAttachmentFileName(name: name, kind: kind))
    do {
        try data.write(to: url, options: .atomic)
    } catch {
        try? FileManager.default.removeItem(at: directory)
        throw error
    }
    return url
}

/// The attachment file at `source` under its safe name in a fresh
/// temporary directory, for the share sheet: the source (the
/// loader's cache) keeps its own name and owner, and what travels
/// is the attachment's name, never a cache file's. A hard link
/// where the file system allows, so a large video is not copied;
/// a copy where it does not. The caller deletes the file and its
/// directory; a failure leaves no empty directory behind.
func linkAttachmentTempFile(source: URL, name: String, kind: AttachmentKind) throws -> URL {
    let directory = try makeAttachmentTempDirectory()
    let url = directory.appendingPathComponent(safeAttachmentFileName(name: name, kind: kind))
    do {
        do {
            try FileManager.default.linkItem(at: source, to: url)
        } catch {
            try FileManager.default.copyItem(at: source, to: url)
        }
    } catch {
        try? FileManager.default.removeItem(at: directory)
        throw error
    }
    return url
}

/// Removes a temp file from `writeAttachmentTempFile` and its directory.
func removeAttachmentTempFile(_ url: URL) {
    try? FileManager.default.removeItem(at: url.deletingLastPathComponent())
}

/// The running total against one byte cap (task 646): the picker
/// copy, the export output and the download each feed it as bytes
/// arrive and stop the moment it reports the cap passed, instead of
/// copying, exporting or downloading the whole source and checking
/// its size after. Exactly at the cap is within it; one byte past
/// is not, and once passed it stays passed.
struct ByteCapState: Equatable, Sendable {
    let limit: Int
    private(set) var total = 0
    private(set) var exceeded = false

    /// Counts `count` more bytes; true when the cap is passed.
    mutating func add(_ count: Int) -> Bool {
        guard count > 0, !exceeded else { return exceeded }
        let sum = total.addingReportingOverflow(count)
        total = sum.overflow ? Int.max : sum.partialValue
        exceeded = total > limit
        return exceeded
    }

    /// Counts an observed running total (a file growing under an
    /// export, a download's bytes written); true past the cap. A
    /// smaller observation never lowers the total.
    mutating func observe(total observed: Int) -> Bool {
        if observed > total { total = observed }
        if total > limit { exceeded = true }
        return exceeded
    }
}

/// A copy stopped by its cap, with the cap it passed.
enum FileCopyCapError: Error, Equatable {
    case exceeded(limitBytes: Int)
}

/// Copies `source` to `destination` in chunks under `limitBytes`,
/// stopping before the chunk that passes the cap is written, so an
/// oversized source costs the cap's worth of disk and reading, not
/// its whole size. The partial destination is the caller's to
/// remove, as with a failed `copyItem`.
func copyFileWithCap(from source: URL, to destination: URL, limitBytes: Int) throws {
    let reading = try FileHandle(forReadingFrom: source)
    defer { try? reading.close() }
    guard FileManager.default.createFile(atPath: destination.path, contents: nil) else {
        throw CocoaError(.fileWriteUnknown)
    }
    let writing = try FileHandle(forWritingTo: destination)
    defer { try? writing.close() }
    var cap = ByteCapState(limit: limitBytes)
    while let chunk = try reading.read(upToCount: 1024 * 1024), !chunk.isEmpty {
        if cap.add(chunk.count) {
            throw FileCopyCapError.exceeded(limitBytes: limitBytes)
        }
        try writing.write(contentsOf: chunk)
    }
}
