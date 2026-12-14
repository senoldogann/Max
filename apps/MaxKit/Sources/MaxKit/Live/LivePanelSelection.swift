/// The inspector issues a watch request only after the owner asks for the
/// selected surface. Browsing in the open chat can supply its own frame.
struct LivePanelSelection {
    enum Presentation: Equatable {
        case preview
        case browser
        case chatBrowser
        case desktop
    }

    private(set) var choice: LiveStreamChoice
    private(set) var startRequest: LiveStreamChoice?

    init(choice: LiveStreamChoice) {
        self.choice = choice
    }

    mutating func select(_ choice: LiveStreamChoice) {
        guard self.choice != choice else { return }
        self.choice = choice
        startRequest = nil
    }

    mutating func open() {
        startRequest = choice
    }

    func presentation(hasChatBrowser: Bool) -> Presentation {
        switch startRequest {
        case .browser: return .browser
        case .desktop: return .desktop
        case nil: return choice == .browser && hasChatBrowser ? .chatBrowser : .preview
        }
    }
}
