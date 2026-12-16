import Foundation

/// One picture a message carries, as the bubble draws it (task 623):
/// a picture Max drew for its reply, or an image the owner sent. Only
/// image attachments become pictures; a PDF, a text file and a kind
/// this build does not know stay off the bubble, and the message
/// reads as its text, as it does today.
public struct ChatPicture: Identifiable, Hashable, Sendable {
    /// The attachment's id: the bytes come from
    /// `GET /v1/attachments/{id}`.
    public let id: String
    /// The stored file's name, for the share sheet; a drawn picture
    /// is `drawing.png`.
    public let name: String
    /// The picture's pixel size, when the engine sent one. It
    /// reserves the bubble's shape before the bytes arrive, so the
    /// transcript does not jump as pictures load.
    public let width: Int?
    public let height: Int?

    public init(id: String, name: String, width: Int?, height: Int?) {
        self.id = id
        self.name = name
        self.width = width
        self.height = height
    }

    /// Width over height, when the engine sent a usable size.
    public var knownAspectRatio: Double? {
        pictureAspectRatio(width: width, height: height)
    }

    /// Width over height, for the placeholder's shape; square when
    /// the engine sent no usable size.
    public var aspectRatio: Double {
        knownAspectRatio ?? 1
    }
}

/// Width over height for a pixel size, nil when either side is
/// missing or not positive.
package func pictureAspectRatio(width: Int?, height: Int?) -> Double? {
    guard let width, let height, width > 0, height > 0 else { return nil }
    return Double(width) / Double(height)
}

/// Whether an attachment id is safe to put in the
/// `/v1/attachments/{id}` path: letters, digits and hyphens only, 1 to
/// 64 of them. An id from the engine or a cached transcript that is
/// anything else (`../conversations/x`) never becomes a request, so a
/// bad id cannot steer the bearer-token GET to another route.
package func isSafeAttachmentID(_ id: String) -> Bool {
    guard (1...64).contains(id.utf8.count) else { return false }
    return id.utf8.allSatisfy { byte in
        (byte >= 0x30 && byte <= 0x39) || (byte >= 0x41 && byte <= 0x5A)
            || (byte >= 0x61 && byte <= 0x7A) || byte == 0x2D
    }
}

/// The pictures one stored message carries, in the engine's order.
package func chatPictures(from message: MessageOut) -> [ChatPicture] {
    message.attachments.compactMap { attachment in
        guard attachment.kind == .image, isSafeAttachmentID(attachment.id) else { return nil }
        return ChatPicture(
            id: attachment.id,
            name: attachment.name,
            width: attachment.width,
            height: attachment.height
        )
    }
}

/// How a picture sits in its bubble: at most `maxWidth` wide and
/// `maxHeight` tall, its own shape kept, and never wider than
/// `laneWidth`, the width the bubble proposes to its content (nil
/// when the layout asks for the ideal size). `ChatPictureFrame` lays
/// the placeholder, the failed state's floor and the loaded picture
/// out with it, so all three take the same box and the transcript
/// does not jump. Pure, so the sizing is tested without a view.
package func chatPictureSize(
    aspectRatio: Double, maxWidth: Double, maxHeight: Double, laneWidth: Double? = nil
) -> (width: Double, height: Double) {
    let ratio = aspectRatio.isFinite && aspectRatio > 0 ? aspectRatio : 1
    let widest = min(maxWidth, max(0, laneWidth ?? maxWidth))
    let width = min(widest, maxHeight * ratio)
    return (width, width / ratio)
}

/// How a photo the owner sent sits in its tile (tasks 791/903): its own
/// shape fitted inside a `box` by `box` square, never stretched past one
/// point per pixel, so a tiny picture keeps its size. A photo with no
/// usable size takes the whole square until its bytes say otherwise.
/// Pure, so the sizing is tested without a view.
package func sentPhotoSize(
    pixelWidth: Int?, pixelHeight: Int?, box: Double
) -> (width: Double, height: Double) {
    guard let pixelWidth, let pixelHeight, pixelWidth > 0, pixelHeight > 0 else {
        return (box, box)
    }
    let width = Double(pixelWidth)
    let height = Double(pixelHeight)
    let longest = max(width, height)
    guard longest > box else { return (width, height) }
    // Normalize first so the longer side is exactly the box edge.
    return (box * (width / longest), box * (height / longest))
}

/// Rows share the tallest photo's height, and each row's right edge
/// aligns with the widest row's, the owner's side (task 903). Both
/// measurement and placement use these frames so a wrap cannot shift
/// the next message.
package func sentPhotoFrames(sizes: [CGSize], limit: CGFloat, spacing: CGFloat) -> [CGRect] {
    var frames: [CGRect] = []
    var origin = CGPoint(x: 0, y: 0)
    var rowHeight: CGFloat = 0
    for size in sizes {
        if origin.x > 0, origin.x + size.width > limit {
            origin = CGPoint(x: 0, y: origin.y + rowHeight + spacing)
            rowHeight = 0
        }
        frames.append(CGRect(origin: origin, size: size))
        origin.x += size.width + spacing
        rowHeight = max(rowHeight, size.height)
    }
    // Foundation off Apple platforms has no CGRect edge accessors, so
    // the edges come from origin and size.
    func right(_ frame: CGRect) -> CGFloat { frame.origin.x + frame.size.width }
    let widest = frames.map(right).max() ?? 0
    return frames.map { frame in
        let rowRight = frames.filter { $0.origin.y == frame.origin.y }.map(right).max() ?? widest
        let origin = CGPoint(x: frame.origin.x + widest - rowRight, y: frame.origin.y)
        return CGRect(origin: origin, size: frame.size)
    }
}

/// Round offered space inward and occupied space outward so a row
/// stays inside its allocated width even after pixel snapping.
package func sentPhotoPixelWidth(
    _ width: CGFloat, scale: CGFloat, rule: FloatingPointRoundingRule
) -> CGFloat {
    let displayScale = scale.isFinite && scale >= 1 ? scale : 1
    return (width * displayScale).rounded(rule) / displayScale
}

/// The longest side, in pixels, a bubble picture decodes to: the box
/// it draws in at `scale` pixels per point. With a known shape that is
/// the fitted box's longest side; without one the picture may turn out
/// tall or wide, so the larger bound is kept. The lane only ever makes
/// the box smaller, so this never draws a picture soft.
package func chatPictureThumbnailPixelSize(
    aspectRatio: Double?, maxWidth: Double, maxHeight: Double, scale: Double
) -> Int {
    let pixelsPerPoint = scale.isFinite && scale >= 1 ? scale : 1
    let longest: Double
    if let aspectRatio {
        let box = chatPictureSize(aspectRatio: aspectRatio, maxWidth: maxWidth, maxHeight: maxHeight)
        longest = max(box.width, box.height)
    } else {
        longest = max(maxWidth, maxHeight)
    }
    return max(1, Int((longest * pixelsPerPoint).rounded(.up)))
}
