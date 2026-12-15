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
