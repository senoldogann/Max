/// Where the Mac shows Max's mascot while it reads a chat.
///
/// The mascot has one place at a time (owner, 2026-12-16, task 795): the
/// inspector's header while that panel is open; while it is closed, the
/// chat itself, as on the iPhone — centred above the quiet prompt of an
/// empty chat, else at the top centre of the chat column. The rail shows
/// its smaller mascot only where neither the chat nor the inspector does.
public enum ChatMascotPlacement: String, CaseIterable, Equatable, Sendable {
    /// The header of the chat's inspector.
    case inspector
    /// Centred above the quiet prompt of an empty chat.
    case emptyChat
    /// At the top centre of a chat with messages, the iPhone header's place.
    case chatHeader

    /// The mascot's accessibility identifier in this place, so a test can
    /// say where it is.
    public var accessibilityIdentifier: String {
        switch self {
        case .inspector: return "mascot-inspector"
        case .emptyChat: return "mascot-chat-empty"
        case .chatHeader: return "mascot-chat-header"
        }
    }
}

/// The large mascot's place, from the window's state alone: the
/// inspector while it is open, else the chat — its middle while it is
/// empty, its top centre once it has messages. The other destinations
/// show no large mascot.
///
/// `showsEmptyChat` is `ChatSession.showsEmptyChat`, the same condition
/// the chat fills with its prompt, so the mascot and the prompt never
/// disagree.
public func chatMascotPlacement(
    isChatShown: Bool, inspectorIsOpen: Bool, showsEmptyChat: Bool
) -> ChatMascotPlacement? {
    guard isChatShown else { return nil }
    if inspectorIsOpen { return .inspector }
    return showsEmptyChat ? .emptyChat : .chatHeader
}

/// Whether the Mac rail shows its own mascot: only where no large one
/// shows, so the mascot is never on screen twice. A chat always shows
/// one (in the inspector header or in the chat), and so does an open
/// inspector over any page; on a page with the panel closed the rail
/// mascot is the one, carrying the connection dot and approvals badge.
public func railShowsMascot(isChatShown: Bool, inspectorIsOpen: Bool) -> Bool {
    !isChatShown && !inspectorIsOpen
}

/// Whether the empty chat's centre mascot bobs gently while it waits.
/// Reduce Motion keeps it still; `AvatarView` already holds its clip
/// still under the same setting, so the whole mascot is motionless.
public func emptyChatMascotBobs(reduceMotion: Bool) -> Bool {
    !reduceMotion
}
