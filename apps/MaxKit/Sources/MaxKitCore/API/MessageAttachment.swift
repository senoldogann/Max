import Foundation

/// What one stored attachment's bytes are, mirroring the engine's
/// `AttachmentKind`: an image, a PDF or a text file.
///
/// An unknown value from a newer engine decodes as `.unknown` instead of
/// failing the whole transcript, and the message shows as it does today:
/// its text, with no picture for a kind this build cannot draw (task 623).
public enum AttachmentKind: OpenEnum {
    case image
    case pdf
    case text
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "image": self = .image
        case "pdf": self = .pdf
        case "text": self = .text
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .image: return "image"
        case .pdf: return "pdf"
        case .text: return "text"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One stored file a message carries, as the message routes list it in
/// `attachments` (task 623): the owner's upload, or a picture Max drew
/// for its reply (`generate_image`, task 331). The bytes themselves come
/// from `GET /v1/attachments/{id}`; this row is only what the bubble
/// needs to reserve the picture's shape before they arrive.
///
/// `width` and `height` are set for an image and null for a PDF or a
/// text file, which have no dimensions to show.
public struct MessageAttachmentOut: Codable, Equatable, Sendable {
    public var id: String
    public var kind: AttachmentKind
    public var name: String
    public var byteSize: Int
    public var width: Int?
    public var height: Int?

    public init(
        id: String,
        kind: AttachmentKind,
        name: String,
        byteSize: Int,
        width: Int?,
        height: Int?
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
