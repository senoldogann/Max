import Foundation

/// What kind of file a share carries, by the engine's intake rules
/// (`docs/composer-attachments.md`): images convert to JPEG, a PDF
/// goes as itself, text goes as fenced text, and an MP4 or MOV video
/// goes as itself, kept and uploaded from its file, never read into
/// the extension's memory. Anything else maxd refuses, so the sheet
/// refuses it first (task 444).
public enum ShareFileKind: Equatable, Sendable {
    case image
    case pdf
    case text
    case video

    /// The kind a file name and content type name, or nil when maxd
    /// cannot take the file. The name decides for text, as in the
    /// engine; the type decides for images, so a misnamed photo
    /// still converts.
    public static func of(name: String, contentType: String) -> ShareFileKind? {
        let ext = (name as NSString).pathExtension.lowercased()
        if ["jpg", "jpeg", "png", "heic", "heif"].contains(ext)
            || contentType.hasPrefix("image/")
        {
            return .image
        }
        if ext == "pdf" || contentType == "application/pdf" { return .pdf }
        if ["mp4", "mov"].contains(ext)
            || ["video/mp4", "video/quicktime"].contains(contentType)
        {
            return .video
        }
        if ["txt", "md", "markdown", "csv", "json"].contains(ext) { return .text }
        return nil
    }

    /// The most bytes one file of this kind may carry, after any
    /// image conversion: the engine's per-file caps.
    var byteCap: Int {
        switch self {
        case .image, .text: 5 * 1024 * 1024
        case .pdf: 20 * 1024 * 1024
        // The engine's video cap (task 574). A share still counts a
        // video toward the sheet's 20 MiB total below, so the sheet
        // refuses a larger video before it is kept.
        case .video: 200 * 1024 * 1024
        }
    }
}

/// Why the sheet leaves a file out of a share.
public enum ShareAdmissionRefusal: Equatable, Sendable {
    case unsupported
    case tooManyFiles
    case tooLarge

    /// The sheet's problem line for this refusal, naming the file
    /// when the file itself is the problem.
    public func message(fileName: String) -> String {
        switch self {
        case .unsupported:
            String(
                format: String(
                    localized: "Max can't take %@. It won't be sent.", bundle: .module
                ),
                fileName
            )
        case .tooManyFiles:
            String(
                localized: "Max can take up to five files in one message. The rest won't be sent.",
                bundle: .module
            )
        case .tooLarge:
            String(
                localized: "These files are over Max's 20 MB limit for one message. The rest can still be sent.",
                bundle: .module
            )
        }
    }
}

/// The sheet's running count against the engine's per-message
/// limits (five files, 20 MiB stored in total; a video counts
/// toward both), checked on the bytes that will actually be kept,
/// after image conversion. The
/// extension has no token or network, so these mirror
/// `engine/src/maxd/attachments/limits.py` by hand.
public struct ShareAdmission: Equatable, Sendable {
    public static let maxFiles = 5
    public static let maxTotalBytes = 20 * 1024 * 1024

    public private(set) var fileCount = 0
    public private(set) var totalBytes = 0

    public init() {}

    /// Admits one file, or says why it stays out. A refused file
    /// changes nothing, so the rest of the share can still go.
    public mutating func admit(kind: ShareFileKind?, bytes: Int) -> ShareAdmissionRefusal? {
        guard let kind else { return .unsupported }
        guard fileCount < Self.maxFiles else { return .tooManyFiles }
        guard bytes <= kind.byteCap, totalBytes + bytes <= Self.maxTotalBytes
        else { return .tooLarge }
        fileCount += 1
        totalBytes += bytes
        return nil
    }
}
