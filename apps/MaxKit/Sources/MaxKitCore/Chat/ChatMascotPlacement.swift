/// Where the Mac shows Max's mascot while it reads a chat.
///
/// With the inspector closed the mascot stays in the chat (owner,
/// 2026-12-16, task 854, superseding task 795): centred above the
/// quiet prompt of an empty chat, else at the top centre of the chat
/// column, at the size chosen in Appearance settings. While the
/// inspector is open it moves into the inspector header instead
/// (owner, 2026-12-16 21:38, task 897), so it never covers the
/// transcript. The rail shows its smaller mascot only where the chat
/// does not, so the mascot is never on screen twice.
public enum ChatMascotPlacement: String, CaseIterable, Equatable, Sendable {
    /// Centred above the quiet prompt of an empty chat.
    case emptyChat
    /// At the top centre of a chat with messages, the iPhone header's place.
    case chatHeader
    /// In the inspector header, while the inspector is open (task 897).
    case inspectorHeader

    /// The mascot's accessibility identifier in this place, so a test can
    /// say where it is.
    public var accessibilityIdentifier: String {
        switch self {
        case .emptyChat: return "mascot-chat-empty"
        case .chatHeader: return "mascot-chat-header"
        case .inspectorHeader: return "mascot-inspector-header"
        }
    }
}

/// The large mascot's place, from the window's state alone: the
/// inspector header while the inspector is open (task 897), else the
/// chat's middle while it is empty and its top centre once it has
/// messages. The other destinations show no large mascot; off the
/// chat the rail's smaller mascot is the one, inspector or not.
///
/// `showsEmptyChat` is `ChatSession.showsEmptyChat`, the same condition
/// the chat fills with its prompt, so the mascot and the prompt never
/// disagree.
public func chatMascotPlacement(
    isChatShown: Bool, showsEmptyChat: Bool, isInspectorShown: Bool
) -> ChatMascotPlacement? {
    guard isChatShown else { return nil }
    if isInspectorShown { return .inspectorHeader }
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
