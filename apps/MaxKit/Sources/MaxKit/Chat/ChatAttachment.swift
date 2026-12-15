import Foundation

/// One file a chat message carries, as the bubble draws it
/// (task 574). The bytes load through `AttachmentLoader` by `id`;
/// `width` and `height` size an image before its bytes arrive and
/// are absent for a file with no dimensions to show.
public struct ChatAttachment: Identifiable, Hashable, Sendable {
    public let id: String
    public let kind: AttachmentKind
    public let name: String
    public let byteSize: Int
    public let width: Int?
    public let height: Int?

    public init(
        id: String, kind: AttachmentKind, name: String, byteSize: Int,
        width: Int?, height: Int?
    ) {
        self.id = id
        self.kind = kind
        self.name = name
        self.byteSize = byteSize
        self.width = width
        self.height = height
    }

    /// The attachment as the engine stored it, mapped at the edge
    /// like the rest of the message.
    public init(_ out: MessageAttachmentOut) {
        self.init(
            id: out.id, kind: out.kind, name: out.name, byteSize: out.byteSize,
            width: out.width, height: out.height
        )
    }

    /// The wire form again, so the chat cache round-trips an
    /// attachment exactly as the engine sent it.
    var out: MessageAttachmentOut {
        MessageAttachmentOut(
            id: id, kind: kind, name: name, byteSize: byteSize,
            width: width, height: height
        )
    }
}
