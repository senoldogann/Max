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

/// The composer attachment limits the engine enforces, as
/// `GET /v1/version` reports them beside the `attachments` feature.
///
/// The app reads these instead of keeping its own copy, so a limit
/// changes with the engine alone. Sizes are bytes; `textSuffixes`
/// are lowercased with their dot.
public struct AttachmentLimitsOut: Codable, Equatable, Sendable {
    public var maxPerMessage: Int
    public var maxMessageBytes: Int
    public var maxMessagePDFPages: Int
    public var maxUploadBytes: Int
    public var imageMaxEdgePx: Int
    public var imageMaxBytes: Int
    public var imageMediaTypes: [String]
    public var pdfMaxBytes: Int
    public var pdfMaxPages: Int
    public var textMaxBytes: Int
    public var textSuffixes: [String]
    /// The video limits, absent from an engine that predates video
    /// attachments (task 574 patch B): nil then, never a decode
    /// failure, and that engine takes no video — the app's own video
    /// table applies only before any limits arrive at all.
    public var videoMaxBytes: Int?
    public var videoMediaTypes: [String]?

    public init(
        maxPerMessage: Int,
        maxMessageBytes: Int,
        maxMessagePDFPages: Int,
        maxUploadBytes: Int,
        imageMaxEdgePx: Int,
        imageMaxBytes: Int,
        imageMediaTypes: [String],
        pdfMaxBytes: Int,
        pdfMaxPages: Int,
        textMaxBytes: Int,
        textSuffixes: [String],
        videoMaxBytes: Int? = nil,
        videoMediaTypes: [String]? = nil
    ) {
        self.maxPerMessage = maxPerMessage
        self.maxMessageBytes = maxMessageBytes
        self.maxMessagePDFPages = maxMessagePDFPages
        self.maxUploadBytes = maxUploadBytes
        self.imageMaxEdgePx = imageMaxEdgePx
        self.imageMaxBytes = imageMaxBytes
        self.imageMediaTypes = imageMediaTypes
        self.pdfMaxBytes = pdfMaxBytes
        self.pdfMaxPages = pdfMaxPages
        self.textMaxBytes = textMaxBytes
        self.textSuffixes = textSuffixes
        self.videoMaxBytes = videoMaxBytes
        self.videoMediaTypes = videoMediaTypes
    }

    enum CodingKeys: String, CodingKey {
        case maxPerMessage = "max_per_message"
        case maxMessageBytes = "max_message_bytes"
        case maxMessagePDFPages = "max_message_pdf_pages"
        case maxUploadBytes = "max_upload_bytes"
        case imageMaxEdgePx = "image_max_edge_px"
        case imageMaxBytes = "image_max_bytes"
        case imageMediaTypes = "image_media_types"
        case pdfMaxBytes = "pdf_max_bytes"
        case pdfMaxPages = "pdf_max_pages"
        case textMaxBytes = "text_max_bytes"
        case textSuffixes = "text_suffixes"
        case videoMaxBytes = "video_max_bytes"
        case videoMediaTypes = "video_media_types"
    }
}
