/// The menu bar panel's stop note: who may write it and when it is cleared.
///
/// The status poll now runs for the life of the app (task 584), so only the
/// stop's result still belongs to the panel. The owner can press Stop, close
/// the panel and open it again while the stop still runs; the result then
/// belongs on screen when the panel is open when the stop ends, even though
/// that is a later opening (review of task 420, item 2). Nothing is written
/// while the panel is closed, so a stop that ends with the panel closed stays
/// invisible, as before (audit finding M97).
public struct MenuBarPanelState: Equatable, Sendable {
    /// True while the panel is open.
    public private(set) var isOpen = false
    /// The result of the last stop while the panel is open, or nil.
    public private(set) var resultText: String?

    public init() {}

    /// The panel opened: the stop note starts empty, so a stop that ended
    /// after the last close does not greet the owner here.
    public mutating func open() {
        isOpen = true
        resultText = nil
    }

    /// The panel closed: forget the stop note and stop every write until the
    /// next `open()`.
    public mutating func close() {
        isOpen = false
        resultText = nil
    }

    /// A stop begins: its old note goes away while the panel shows it.
    public mutating func beginStop() {
        guard isOpen else { return }
        resultText = nil
    }

    /// Keeps a stop's result, or clears it with nil, while the panel is open.
    /// The opening the stop started in does not matter: a close and reopen
    /// between the press and the end still shows the result.
    public mutating func recordStopResult(_ text: String?) {
        guard isOpen else { return }
        resultText = text
    }
}
