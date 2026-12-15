import Foundation

/// The words the Needs you entry and its rows show (task 334).
public enum NeedsYouCopy {

    /// The entry's name in the drawer and the Mac sidebar.
    public static var title: String {
        String(localized: localized("Needs you", table: "NeedsYou"))
    }

    /// The kind's own sentence, shown above the row's title.
    public static func sentence(for kind: NeedsYouItemKind) -> String {
        let key: String.LocalizationValue
        switch kind {
        case .approval: key = "Approvals"
        case .question: key = "Questions"
        case .blocked: key = "Blocked runs"
        }
        return String(localized: localized(key, table: "NeedsYou"))
    }
}
