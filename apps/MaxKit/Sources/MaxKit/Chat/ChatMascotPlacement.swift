/// Where the Mac shows Max's mascot while it reads a chat.
///
/// One mascot at a time: the inspector's place while that panel is open, a
/// place in the chat column while it is closed.
public enum ChatMascotPlacement: String, CaseIterable, Equatable, Sendable {
    /// The top of the chat's inspector, above its panel bar.
    case inspector
    /// Centred above the quiet prompt of an empty chat.
    case emptyChat
    /// The transcript's first row, scrolling with the messages.
    case transcriptTop

    /// The mascot's accessibility identifier in this place, so a test can
    /// say where it is.
    public var accessibilityIdentifier: String {
        switch self {
        case .inspector: return "mascot-inspector"
        case .emptyChat: return "mascot-chat-empty"
        case .transcriptTop: return "mascot-chat-transcript"
        }
    }
}

/// The one place the mascot shows, from the window's state alone: the
/// inspector while it is open, else the chat column — above the prompt while
/// the chat is empty, and the transcript's first row once it has something
/// to read. Nothing on the other destinations, so the window never shows two
/// and the sidebar carries none.
///
/// `showsEmptyChat` is `ChatSession.showsEmptyChat`, the same condition the
/// chat fills with its prompt, so the mascot and the prompt never disagree.
public func chatMascotPlacement(
    isChatShown: Bool, inspectorIsOpen: Bool, showsEmptyChat: Bool
) -> ChatMascotPlacement? {
    guard isChatShown else { return nil }
    if inspectorIsOpen { return .inspector }
    return showsEmptyChat ? .emptyChat : .transcriptTop
}
