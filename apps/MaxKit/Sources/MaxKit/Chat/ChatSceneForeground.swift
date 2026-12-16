/// The scene owns chat foreground state, not the view value that started a task.
///
/// Keep this object for the lifetime of the scene. The scene phase observer is
/// the only input. A start (cold or after reconnect) binds the current session
/// to the latest observation before its watch can start.
@MainActor
public final class ChatSceneForeground {
    // Until the scene reports its first phase, do not start foreground polling.
    private var active = false
    private weak var session: ChatSession?

    public init() {}

    public func sceneChanged(isActive: Bool) {
        guard active != isActive else { return }
        active = isActive
        session?.setForegroundActive(active)
    }

    public func start(_ session: ChatSession) async -> ChatStartOutcome {
        self.session = session
        session.setForegroundActive(active)
        return await session.start()
    }

    public func detach() {
        session = nil
    }
}
