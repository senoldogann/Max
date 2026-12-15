/// The inspector issues a watch request only after the owner asks for the
/// selected surface. Browsing in the open chat can supply its own frame.
/// The full live viewer is opened to watch, so there picking a surface
/// asks for it at once (`opensOnSelect`).
///
/// The caller holds the selection, so the Mac inspector's status line and
/// buttons under the panel name the picture the panel shows, and the
/// viewer window opens on the same stream.
public struct LivePanelSelection: Equatable, Sendable {
    public enum Presentation: Equatable, Sendable {
        case preview
        case browser
        case chatBrowser
        case desktop
    }

    public private(set) var choice: LiveStreamChoice
    public private(set) var startRequest: LiveStreamChoice?
    private let opensOnSelect: Bool

    public init(choice: LiveStreamChoice, opensOnSelect: Bool = false) {
        self.choice = choice
        self.opensOnSelect = opensOnSelect
        startRequest = opensOnSelect ? choice : nil
    }

    public mutating func select(_ choice: LiveStreamChoice) {
        guard self.choice != choice else { return }
        self.choice = choice
        startRequest = opensOnSelect ? choice : nil
    }

    public mutating func open() {
        startRequest = choice
    }

    /// The panel left the screen: a stream it opened is no longer asked
    /// for, so coming back starts nothing until the owner asks again.
    public mutating func close() {
        guard !opensOnSelect else { return }
        startRequest = nil
    }

    public func presentation(hasChatBrowser: Bool) -> Presentation {
        switch startRequest {
        case .browser: return .browser
        case .desktop: return .desktop
        case nil: return choice == .browser && hasChatBrowser ? .chatBrowser : .preview
        }
    }
}
