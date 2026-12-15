import Foundation
import ImageIO

/// The longest side the large viewer decodes a picture to. The
/// engine's own image limit is smaller, so a drawn picture opens at
/// its full size; the bound only keeps a stray huge upload from
/// costing more memory than a screen can show.
let chatPictureViewerMaxPixelSize = 4096

/// Decodes a picture's bytes into a `CGImage` whose longest side is at
/// most `maxPixelSize`, its orientation applied. Returns nil when the
/// payload is not a decodable image. ImageIO scales while it decodes,
/// so a 2048 px picture drawn 280 pt wide never holds its full pixels;
/// the thumbnail is decoded here, not at draw time. Synchronous and
/// pure: call it through `downsampleChatPicture` from the main actor.
func decodeChatPicture(_ data: Data, maxPixelSize: Int) -> CGImage? {
    let sourceOptions = [kCGImageSourceShouldCache: false] as CFDictionary
    guard let source = CGImageSourceCreateWithData(data as CFData, sourceOptions),
        CGImageSourceGetCount(source) > 0
    else {
        return nil
    }
    let options =
        [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: max(1, maxPixelSize),
        ] as [CFString: Any] as CFDictionary
    return CGImageSourceCreateThumbnailAtIndex(source, 0, options)
}

/// `decodeChatPicture` off the main actor, as the live view's frames
/// decode: a picture arriving while the transcript scrolls never
/// stalls the scroll.
func downsampleChatPicture(_ data: Data, maxPixelSize: Int) async -> CGImage? {
    await Task.detached(priority: .userInitiated) {
        decodeChatPicture(data, maxPixelSize: maxPixelSize)
    }.value
}

/// The file name a shared picture gets: the stored name with path
/// separators, colons and NUL replaced, and `drawing.png` for a name
/// that is empty or only `.` or `..` once cleaned.
func chatPictureShareName(_ name: String) -> String {
    let unsafe: Set<Character> = ["/", "\\", ":", "\u{0}"]
    let cleaned = String(name.map { unsafe.contains($0) ? "-" : $0 })
        .trimmingCharacters(in: .whitespacesAndNewlines)
    if cleaned.isEmpty || cleaned == "." || cleaned == ".." {
        return "drawing.png"
    }
    return cleaned
}

/// The folder a shared picture is written to, one per attachment id
/// under the temporary directory, so two pictures with the same name
/// (every drawn one is `drawing.png`) never share a path.
func chatPictureShareFolder(id: String, in temporary: URL) -> URL {
    temporary
        .appendingPathComponent("chat-pictures", isDirectory: true)
        .appendingPathComponent(isSafeAttachmentID(id) ? id : "picture", isDirectory: true)
}

/// Writes a picture's bytes as a file the share sheet can hand on,
/// off the main actor (a picture can be several megabytes). Nil when
/// it cannot be written; the viewer then shows no share circle.
func writeChatPictureShareFile(_ data: Data, id: String, name: String) async -> URL? {
    await Task.detached(priority: .utility) {
        let folder = chatPictureShareFolder(
            id: id, in: FileManager.default.temporaryDirectory
        )
        do {
            try FileManager.default.createDirectory(
                at: folder, withIntermediateDirectories: true
            )
            let url = folder.appendingPathComponent(chatPictureShareName(name))
            try data.write(to: url, options: .atomic)
            return url
        } catch {
            return nil
        }
    }.value
}

/// Deletes a share file and its per-picture folder when the viewer
/// closes, off the main actor.
func removeChatPictureShareFile(_ url: URL) {
    Task.detached(priority: .utility) {
        try? FileManager.default.removeItem(at: url.deletingLastPathComponent())
    }
}
