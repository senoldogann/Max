/// Where the Mac shows Max's mascot while it reads a chat.
///
/// The mascot stays in the chat (owner, 2026-12-16, task 854,
/// superseding task 795): centred above the quiet prompt of an empty
/// chat, else at the top centre of the chat column, at the size
/// chosen in Appearance settings — whether the inspector is open or
/// closed. The inspector header carries the name and rename pencil
/// only. The rail shows its smaller mascot only where the chat does
/// not, so the mascot is never on screen twice.
public enum ChatMascotPlacement: String, CaseIterable, Equatable, Sendable {
    /// Centred above the quiet prompt of an empty chat.
    case emptyChat
    /// At the top centre of a chat with messages, the iPhone header's place.
    case chatHeader

    /// The mascot's accessibility identifier in this place, so a test can
    /// say where it is.
    public var accessibilityIdentifier: String {
        switch self {
        case .emptyChat: return "mascot-chat-empty"
        case .chatHeader: return "mascot-chat-header"
        }
    }
}

/// The large mascot's place, from the window's state alone: the chat's
/// middle while it is empty, its top centre once it has messages. The
/// inspector being open changes nothing (task 854). The other
/// destinations show no large mascot.
///
/// `showsEmptyChat` is `ChatSession.showsEmptyChat`, the same condition
/// the chat fills with its prompt, so the mascot and the prompt never
/// disagree.
public func chatMascotPlacement(
    isChatShown: Bool, showsEmptyChat: Bool
) -> ChatMascotPlacement? {
    guard isChatShown else { return nil }
    return showsEmptyChat ? .emptyChat : .chatHeader
}

/// Whether the Mac rail shows its own mascot: only where the chat
/// shows no large one, so the mascot is never on screen twice. On a
/// page the rail mascot is the one, carrying the connection dot and
/// approvals badge, inspector open or closed.
public func railShowsMascot(isChatShown: Bool) -> Bool {
    !isChatShown
}

/// Whether the empty chat's centre mascot bobs gently while it waits.
/// Reduce Motion keeps it still; `AvatarView` already holds its clip
/// still under the same setting, so the whole mascot is motionless.
public func emptyChatMascotBobs(reduceMotion: Bool) -> Bool {
    !reduceMotion
}
