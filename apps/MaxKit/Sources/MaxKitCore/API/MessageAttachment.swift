import Foundation

/// What kind of file a message attachment is, mirroring the engine's
/// `AttachmentKind` (docs/composer-attachments.md, task 574).
///
/// The engine stores image, PDF and text today; `video` is already
/// known here so the video patch needs no wire change, and a kind
/// from a newer engine decodes as `.unknown` instead of failing the
/// message that carries it.
public enum AttachmentKind: OpenEnum, Hashable {
    case image
    case pdf
    case text
    case video
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "image": self = .image
        case "pdf": self = .pdf
        case "text": self = .text
        case "video": self = .video
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .image: return "image"
        case .pdf: return "pdf"
        case .text: return "text"
        case .video: return "video"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One stored file a message carries, as the message routes return
/// it. The bytes themselves load through `GET /v1/attachments/{id}`;
/// `width` and `height` are set for an image and absent for a file
/// with no dimensions to show.
public struct MessageAttachmentOut: Codable, Equatable, Sendable {
    public var id: String
    public var kind: AttachmentKind
    public var name: String
    public var byteSize: Int
    public var width: Int?
    public var height: Int?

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

    enum CodingKeys: String, CodingKey {
        case id
        case kind
        case name
        case byteSize = "byte_size"
        case width
        case height
    }
}
