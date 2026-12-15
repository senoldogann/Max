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

    /// Width over height, for the placeholder's shape; square when
    /// the engine sent no usable size.
    public var aspectRatio: Double {
        guard let width, let height, width > 0, height > 0 else { return 1 }
        return Double(width) / Double(height)
    }
}

/// The pictures one stored message carries, in the engine's order.
func chatPictures(from message: MessageOut) -> [ChatPicture] {
    (message.attachments ?? []).compactMap { attachment in
        guard attachment.kind == .image else { return nil }
        return ChatPicture(
            id: attachment.id,
            name: attachment.name,
            width: attachment.width,
            height: attachment.height
        )
    }
}

/// How a picture sits in its bubble: at most `maxWidth` wide and
/// `maxHeight` tall, its own shape kept, and never wider than the
/// lane the bubble was proposed. Pure, so the sizing is tested
/// without a view.
func chatPictureSize(
    aspectRatio: Double, maxWidth: Double, maxHeight: Double
) -> (width: Double, height: Double) {
    let ratio = aspectRatio > 0 ? aspectRatio : 1
    let width = min(maxWidth, maxHeight * ratio)
    return (width, width / ratio)
}
