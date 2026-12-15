/// Where the Mac shows Max's large mascot while it reads a chat.
///
/// The rail keeps its own smaller mascot in both states (owner,
/// 2026-12-14). The large one has one place at a time: the inspector's
/// header while that panel is open, and the middle of an empty chat
/// while it is closed.
public enum ChatMascotPlacement: String, CaseIterable, Equatable, Sendable {
    /// The header of the chat's inspector.
    case inspector
    /// Centred above the quiet prompt of an empty chat.
    case emptyChat

    /// The mascot's accessibility identifier in this place, so a test can
    /// say where it is.
    public var accessibilityIdentifier: String {
        switch self {
        case .inspector: return "mascot-inspector"
        case .emptyChat: return "mascot-chat-empty"
        }
    }
}

/// The large mascot's place, from the window's state alone: the
/// inspector while it is open, else the middle of the chat only while
/// the chat is empty. A chat with messages and no inspector shows no
/// large mascot, and neither do the other destinations.
///
/// `showsEmptyChat` is `ChatSession.showsEmptyChat`, the same condition
/// the chat fills with its prompt, so the mascot and the prompt never
/// disagree.
public func chatMascotPlacement(
    isChatShown: Bool, inspectorIsOpen: Bool, showsEmptyChat: Bool
) -> ChatMascotPlacement? {
    guard isChatShown else { return nil }
    if inspectorIsOpen { return .inspector }
    return showsEmptyChat ? .emptyChat : nil
}

/// Whether the empty chat's centre mascot bobs gently while it waits.
/// Reduce Motion keeps it still; `AvatarView` already holds its clip
/// still under the same setting, so the whole mascot is motionless.
public func emptyChatMascotBobs(reduceMotion: Bool) -> Bool {
    !reduceMotion
}
