import Foundation

/// The activity types Max hands off between the Mac and the iPhone.
///
/// Both apps list these in `NSUserActivityTypes`; the system offers a
/// continuation only for a type the receiving app declares.
public enum MaxHandoffActivity {
    /// The open conversation, so the other device opens the same chat.
    public static let chat = "dev.senoldogan.max.chat"
    /// A screen without a conversation, so the other device opens that place.
    public static let screen = "dev.senoldogan.max.screen"
    /// Every type, in the order the Info.plist files list them.
    public static let all: [String] = [chat, screen]
}

/// The keys one handoff puts in `NSUserActivity.userInfo`.
///
/// Only strings go in, so the payload is a property list by construction
/// and the decoder never meets a type it has to trust.
public enum HandoffKey {
    public static let conversationID = "conversation_id"
    public static let title = "title"
    public static let excerpt = "excerpt"
    public static let screen = "screen"
}

/// A conversation handed from one device to the other.
///
/// The id is what the other device opens; the title and the excerpt are
/// there for the receiving side to name the chat before it loads, so both
/// are optional and bounded. A blank id is not a conversation, so the
/// initializer refuses it.
public struct HandoffChat: Equatable, Sendable {
    /// The longest title a handoff carries. A chat title is at most 120
    /// characters in the engine, so nothing is lost here.
    public static let titleLimit = 120
    /// The longest excerpt a handoff carries: one line, as much as a
    /// Spotlight row shows.
    public static let excerptLimit = 180

    public let conversationID: String
    public let title: String?
    public let excerpt: String?

    public init?(conversationID: String, title: String? = nil, excerpt: String? = nil) {
        let id = conversationID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !id.isEmpty else { return nil }
        self.conversationID = id
        self.title = handoffText(title, limit: Self.titleLimit)
        self.excerpt = handoffText(excerpt, limit: Self.excerptLimit)
    }
}

/// One line of handoff text, trimmed, capped at `limit`, or nil when
/// nothing is left.
///
/// A handoff payload is small and must never grow with the message it came
/// from, so the text is collapsed to one line and cut before it is stored.
func handoffText(_ text: String?, limit: Int) -> String? {
    guard let line = oneLineText(text ?? "") else { return nil }
    let capped = line.prefix(limit)
    // Cutting mid-word leaves a trailing space more often than not.
    let trimmed = String(capped).trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.isEmpty ? nil : trimmed
}

/// A place one device asks the other to open: every destination either app
/// has.
///
/// The raw values match the Mac sidebar's destination raw values, so the
/// Mac maps one straight onto the other; the phone has fewer tabs and maps
/// the rest onto its own screens.
public enum HandoffScreen: String, CaseIterable, Sendable {
    case chat
    case activity
    case feed
    case ideas
    case goals
    case schedules
}

/// What a handoff asks the receiving device to do: open a conversation, or
/// open a screen.
public enum HandoffRoute: Equatable, Sendable {
    case chat(HandoffChat)
    case screen(HandoffScreen)
}

/// The `userInfo` for one conversation: the id always, the text when known.
public func handoffUserInfo(for chat: HandoffChat) -> [String: String] {
    var info = [HandoffKey.conversationID: chat.conversationID]
    if let title = chat.title { info[HandoffKey.title] = title }
    if let excerpt = chat.excerpt { info[HandoffKey.excerpt] = excerpt }
    return info
}

/// The conversation a `userInfo` carries, or nil when it has no usable id.
public func handoffChat(fromUserInfo userInfo: [String: Any]?) -> HandoffChat? {
    guard let raw = userInfo?[HandoffKey.conversationID] as? String else { return nil }
    return HandoffChat(
        conversationID: raw,
        title: userInfo?[HandoffKey.title] as? String,
        excerpt: userInfo?[HandoffKey.excerpt] as? String
    )
}

/// The `userInfo` for one screen.
public func screenHandoffUserInfo(for screen: HandoffScreen) -> [String: String] {
    [HandoffKey.screen: screen.rawValue]
}

/// The screen a `userInfo` carries, or nil when it names none of ours.
public func handoffScreen(fromUserInfo userInfo: [String: Any]?) -> HandoffScreen? {
    guard let raw = userInfo?[HandoffKey.screen] as? String else { return nil }
    return HandoffScreen(rawValue: raw)
}

/// Whether an activity type is one of Max's own handoffs.
public func isHandoffActivity(_ activityType: String) -> Bool {
    MaxHandoffActivity.all.contains(activityType)
}

/// The route an activity carries, or nil when the type is not Max's or its
/// payload is unusable: an unknown type, a blank id or an unknown screen
/// never continues.
public func handoffRoute(activityType: String, userInfo: [String: Any]?) -> HandoffRoute? {
    switch activityType {
    case MaxHandoffActivity.chat:
        return handoffChat(fromUserInfo: userInfo).map(HandoffRoute.chat)
    case MaxHandoffActivity.screen:
        return handoffScreen(fromUserInfo: userInfo).map(HandoffRoute.screen)
    default:
        return nil
    }
}

extension NSUserActivity {
    /// The route this activity carries, or nil when it is not Max's or its
    /// payload is unusable.
    ///
    /// The system does not keep `isEligibleForHandoff` set on the activity
    /// it hands over, so the type and the payload are what this checks;
    /// the publisher sets the eligibility flag on the sending side.
    public var maxHandoffRoute: HandoffRoute? {
        handoffRoute(activityType: activityType, userInfo: stringKeyedUserInfo)
    }

    /// The payload with its string keys kept and anything else dropped:
    /// `NSUserActivity.userInfo` is keyed by `AnyHashable`, and Max only
    /// ever writes string keys, so a foreign key is not worth reading.
    private var stringKeyedUserInfo: [String: Any]? {
        guard let payload = userInfo else { return nil }
        var result: [String: Any] = [:]
        for (key, value) in payload {
            guard let key = key as? String else { continue }
            result[key] = value
        }
        return result
    }
}

/// What the receiving app opens for a route: the screen, and the
/// conversation when the route names one.
public struct HandoffOpen: Equatable, Sendable {
    public let screen: HandoffScreen
    public let conversationID: String?

    public init(screen: HandoffScreen, conversationID: String?) {
        self.screen = screen
        self.conversationID = conversationID
    }
}

/// The open decision for a route: a conversation goes to the chat screen
/// with its id, a screen goes to that screen with no conversation, so a
/// continued screen never replaces the chat the owner had open.
public func handoffOpen(for route: HandoffRoute) -> HandoffOpen {
    switch route {
    case .chat(let chat):
        return HandoffOpen(screen: .chat, conversationID: chat.conversationID)
    case .screen(let screen):
        return HandoffOpen(screen: screen, conversationID: nil)
    }
}
