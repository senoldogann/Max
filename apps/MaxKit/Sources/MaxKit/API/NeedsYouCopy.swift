import Foundation

/// The words the Needs you entry and its rows show (task 334).
public enum NeedsYouCopy {

    /// The entry's name in the drawer and the Mac sidebar.
    public static var title: String {
        String(localized: localized("Needs you", table: "NeedsYou"))
    }

    /// The empty state's title, when nothing waits on the owner.
    public static var emptyTitle: LocalizedStringResource {
        localized("Nothing waits on you", table: "NeedsYou")
    }

    /// The empty state's helper line, under its title.
    public static var emptyMessage: LocalizedStringResource {
        localized(
            "Approvals, questions and blocked runs will show up here when they need you.",
            table: "NeedsYou"
        )
    }

    /// The kind's own sentence, shown above the row's title.
    public static func sentence(for kind: NeedsYouItemKind) -> String {
        switch kind {
        case .approval: return String(localized: localized("Approvals", table: "Navigation"))
        case .question: return String(localized: localized("Questions", table: "NeedsYou"))
        case .blocked: return String(localized: localized("Blocked runs", table: "NeedsYou"))
        }
    }
}
