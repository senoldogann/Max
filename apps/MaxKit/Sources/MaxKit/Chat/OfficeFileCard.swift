import Foundation

/// One office file card on a reply (task 865 slice 4): a Word, Excel or
/// PowerPoint file Max created or changed on the Mac.
///
/// The file lives on the Mac, so the Mac card opens it or shows it in
/// Finder and the iPhone card only copies its path; there is never a
/// dead Open button on the iPhone.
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
    /// The file's place on the Mac, shortened to `~/...` under the home.
    public let path: String
    public let fallback: String

    public init(
        id: String,
        name: String,
        format: Format,
        action: Action,
        summary: String,
        sizeBytes: Int?,
        path: String,
        fallback: String
    ) {
        self.id = id
        self.name = name
        self.format = format
        self.action = action
        self.summary = summary
        self.sizeBytes = sizeBytes
        self.path = path
        self.fallback = fallback
    }

    /// The file itself on this Mac, for Open and Show in Finder; nil when
    /// the item named no path this build can open.
    public var fileURL: URL? {
        guard !path.isEmpty else { return nil }
        let expanded = (path as NSString).expandingTildeInPath
        guard expanded.hasPrefix("/") else { return nil }
        return URL(fileURLWithPath: expanded)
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
            fallback: item.fallback
        )
    }
}
