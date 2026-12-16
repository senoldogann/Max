import Foundation

/// A screen an App Intent or a `max://show` link can open.
///
/// The raw value is the word a link uses, `max://show/goals`, and the name
/// the intent offers in the Shortcuts app. The set is the union of both
/// apps' screens: the iPhone has no Activity or Schedules tab, so it opens
/// the profile sheet on that segment instead.
public enum MaxScreen: String, CaseIterable, Sendable {
    case chat
    case activity
    case feed
    case ideas
    case goals
    case schedules

    /// The screen's name in the owner's language.
    public var title: String {
        switch self {
        case .chat: return String(localized: "Chat", table: "Shared", bundle: .module)
        case .activity: return String(localized: "Activity", table: "Shared", bundle: .module)
        case .feed: return String(localized: "Feed", table: "Intents", bundle: .module)
        case .ideas: return String(localized: "Ideas", table: "Intents", bundle: .module)
        case .goals: return String(localized: "Goals", table: "Shared", bundle: .module)
        case .schedules: return String(localized: "Schedules", table: "Shared", bundle: .module)
        }
    }
}
