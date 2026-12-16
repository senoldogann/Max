import Foundation

/// One office file card on a reply (task 865 slice 4): a Word, Excel or
/// PowerPoint file Max created or changed on the Mac.
///
/// The file lives on the Mac, so the Mac card opens it or shows it in
/// Finder and the iPhone card only copies its path; there is never a
/// dead Open button on the iPhone. Both act only on `openPath`, the
/// exact path the engine verified for the card (task 889): `path` is
/// display text, escaped and shortened, and is never acted on or
/// copied. A legacy card without `openPath` keeps its name and action
/// text with its buttons disabled.
public struct OfficeFileCard: Identifiable, Hashable, Sendable {
    public enum Format: Hashable, Sendable {
        case docx
        case xlsx
        case pptx
    }

    public enum Action: Hashable, Sendable {
        case created
        case edited
        case appended
    }

    public let id: String
    public let name: String
    public let format: Format
    public let action: Action
    /// The engine's one-line description, such as a sheet or slide count.
    public let summary: String
    public let sizeBytes: Int?
    /// The file's place on the Mac, shortened to `~/...` under the
    /// home. Display text only.
    public let path: String
    /// The exact absolute path the engine verified for this card, or
    /// empty when the card carries none this build may act on.
    public let openPath: String
    public let fallback: String

    public init(
        id: String,
        name: String,
        format: Format,
        action: Action,
        summary: String,
        sizeBytes: Int?,
        path: String,
        openPath: String = "",
        fallback: String
    ) {
        self.id = id
        self.name = name
        self.format = format
        self.action = action
        self.summary = summary
        self.sizeBytes = sizeBytes
        self.path = path
        self.openPath = openPath
        self.fallback = fallback
    }

    /// The one path this card may act on: the engine's verified
    /// `openPath`, when it is absolute and names a file of this card's
    /// format, so a wire-named path can never make Open launch
    /// something that is not the office file the card claims. Nil
    /// for a legacy
    /// card, an empty or relative path, or a mismatched suffix; the
    /// display `path` is never a fallback.
    public var verifiedPath: String? {
        guard openPath.hasPrefix("/") else { return nil }
        let suffix: String
        switch format {
        case .docx: suffix = "docx"
        case .xlsx: suffix = "xlsx"
        case .pptx: suffix = "pptx"
        }
        guard (openPath as NSString).pathExtension.lowercased() == suffix else { return nil }
        return openPath
    }

    /// The file itself on this Mac, for Open and Show in Finder; nil
    /// when the card carries no verified path, or the path sits
    /// outside the allowed roots: the owner's home and mounted
    /// volumes, the places the engine writes office files. A path
    /// elsewhere on disk is not this card's to open, however exact.
    public var fileURL: URL? {
        #if os(macOS)
            fileURL(home: NSHomeDirectory())
        #else
            nil
        #endif
    }

    func fileURL(home: String) -> URL? {
        guard let verifiedPath else { return nil }
        let roots = [home, "/Volumes"]
        let allowed = roots.contains { root in
            verifiedPath == root || verifiedPath.hasPrefix(root + "/")
        }
        return allowed ? URL(fileURLWithPath: verifiedPath) : nil
    }
}

/// The office file cards a message carries, or none when the envelope is
/// absent, newer, or holds no card this build can draw. A format or
/// action this build does not know is dropped, leaving the reply's
/// fallback words to say it all.
func officeFileCards(from message: MessageOut) -> [OfficeFileCard] {
    guard message.itemsSchema == richItemsSchema, let items = message.items else { return [] }
    return items.compactMap { item in
        guard item.type == "office_file", let name = item.name, !name.isEmpty else { return nil }
        let format: OfficeFileCard.Format
        switch item.format {
        case "docx": format = .docx
        case "xlsx": format = .xlsx
        case "pptx": format = .pptx
        default: return nil
        }
        let action: OfficeFileCard.Action
        switch item.action {
        case "created": action = .created
        case "edited": action = .edited
        case "appended": action = .appended
        default: return nil
        }
        return OfficeFileCard(
            id: item.id,
            name: name,
            format: format,
            action: action,
            summary: item.summary ?? "",
            sizeBytes: item.sizeBytes,
            path: item.path ?? "",
            openPath: item.openPath ?? "",
            fallback: item.fallback
        )
    }
}
