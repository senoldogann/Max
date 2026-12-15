import CoreGraphics
import Foundation

/// Turning what the owner does on the live picture into `LiveInputEvent`s:
/// the pure half of the capture, so the Mac and iPhone gesture layers stay
/// thin adapters and every mapping is a unit test. Nothing here keeps what
/// was typed; events are made, sent and forgotten.

/// The modifier keys held with one key press, as the engine names them.
public struct LiveKeyModifiers: OptionSet, Sendable, Equatable {
    public let rawValue: Int

    public init(rawValue: Int) {
        self.rawValue = rawValue
    }

    public static let shift = LiveKeyModifiers(rawValue: 1 << 0)
    public static let control = LiveKeyModifiers(rawValue: 1 << 1)
    public static let alt = LiveKeyModifiers(rawValue: 1 << 2)
    public static let meta = LiveKeyModifiers(rawValue: 1 << 3)

    /// The chord prefix in the engine's spelling, for example "Shift+Meta+".
    var chordPrefix: String {
        var prefix = ""
        if contains(.control) { prefix += "Control+" }
        if contains(.alt) { prefix += "Alt+" }
        if contains(.shift) { prefix += "Shift+" }
        if contains(.meta) { prefix += "Meta+" }
        return prefix
    }
}

/// The named keys by Mac key code, as the engine's table spells them.
private let liveNamedKeys: [UInt16: String] = [
    36: "Enter", 76: "Enter", 48: "Tab", 49: "Space", 51: "Backspace",
    53: "Escape", 117: "Delete", 114: "Insert", 115: "Home", 119: "End",
    116: "PageUp", 121: "PageDown", 123: "ArrowLeft", 124: "ArrowRight",
    125: "ArrowDown", 126: "ArrowUp", 122: "F1", 120: "F2", 99: "F3",
    118: "F4", 96: "F5", 97: "F6", 98: "F7", 100: "F8", 101: "F9",
    109: "F10", 103: "F11", 111: "F12",
]

/// One Mac key press as an input event, or nil when it has no page meaning
/// (a lone modifier, a dead key still composing, a shortcut the engine's
/// spelling cannot carry). Plain typing travels as text, so letters the
/// engine's key spelling cannot name (Turkish ones, for example) still
/// reach the page; a chord travels as a key, so Meta+A never types "a".
public func liveKeyEvent(
    characters: String,
    ignoringModifiers: String,
    keyCode: UInt16,
    modifiers: LiveKeyModifiers
) -> LiveInputEvent? {
    if let named = liveNamedKeys[keyCode] {
        // Shift+Space is still a space; every other named key keeps its
        // modifiers, so Shift+Tab and Shift+ArrowLeft mean what they mean.
        if named == "Space", modifiers == [.shift] {
            return .text(" ")
        }
        return .key(modifiers.chordPrefix + named)
    }
    let shortcut: LiveKeyModifiers = [.control, .alt, .meta]
    if modifiers.intersection(shortcut).isEmpty {
        guard !characters.isEmpty,
            characters.unicodeScalars.allSatisfy({ $0.value >= 0x20 && $0.value != 0x7f })
        else { return nil }
        return .text(characters)
    }
    guard ignoringModifiers.count == 1,
        let scalar = ignoringModifiers.unicodeScalars.first,
        scalar.value >= 0x21, scalar.value <= 0x7e
    else { return nil }
    return .key(modifiers.chordPrefix + ignoringModifiers)
}

/// The events that turn the keyboard field's old text into its new text:
/// a backspace for each character that left, then the inserted text.
/// Autocorrect replacing a word reads as the same two steps. The field's
/// text itself is never kept anywhere but the field.
public func liveTextDeltaEvents(from old: String, to new: String) -> [LiveInputEvent] {
    let oldCharacters = Array(old)
    let newCharacters = Array(new)
    var shared = 0
    while shared < oldCharacters.count, shared < newCharacters.count,
        oldCharacters[shared] == newCharacters[shared]
    {
        shared += 1
    }
    var events: [LiveInputEvent] = []
    for _ in shared..<oldCharacters.count {
        events.append(.key("Backspace"))
    }
    let inserted = Array(newCharacters.dropFirst(shared))
    // The engine takes at most 500 characters in one text event.
    for start in stride(from: 0, to: inserted.count, by: 500) {
        let chunk = inserted[start..<min(start + 500, inserted.count)]
        events.append(.text(String(chunk)))
    }
    return events
}

/// One tap or click at a picture fraction: move there, press, let go.
public func liveTapEvents(x: Double, y: Double) -> [LiveInputEvent] {
    [
        .move(x: x, y: y),
        .down(x: x, y: y, button: .left, clicks: 1),
        .up(x: x, y: y, button: .left, clicks: 1),
    ]
}

/// One press-drag-release on the picture. Moves before the press and
/// after the release send nothing, so a gesture that ends twice cannot
/// let go of a button it no longer holds.
public struct LiveDragCapture: Sendable, Equatable {
    public private(set) var isDown = false
    private let button: LiveInputButton
    private let clicks: Int

    public init(button: LiveInputButton = .left, clicks: Int = 1) {
        self.button = button
        self.clicks = clicks
    }

    public mutating func begin(x: Double, y: Double) -> [LiveInputEvent] {
        guard !isDown else { return [] }
        isDown = true
        return [.move(x: x, y: y), .down(x: x, y: y, button: button, clicks: clicks)]
    }

    public func move(x: Double, y: Double) -> [LiveInputEvent] {
        isDown ? [.move(x: x, y: y)] : []
    }

    public mutating func end(x: Double, y: Double) -> [LiveInputEvent] {
        guard isDown else { return [] }
        isDown = false
        return [.up(x: x, y: y, button: button, clicks: clicks)]
    }
}

/// One wheel or two-finger scroll at a picture fraction, in CSS pixels,
/// clamped to what the engine accepts. Nil when nothing scrolled.
public func liveWheelEvent(
    x: Double, y: Double, deltaX: Double, deltaY: Double
) -> LiveInputEvent? {
    let clampedX = min(max(deltaX, -4000), 4000)
    let clampedY = min(max(deltaY, -4000), 4000)
    guard clampedX != 0 || clampedY != 0 else { return nil }
    return .wheel(x: x, y: y, deltaX: clampedX, deltaY: clampedY)
}

/// Events waiting to travel, handed out in batches the engine accepts.
/// A drag's moves arrive faster than batches should leave; the view
/// model flushes what is left on a short timer and before handing back.
public struct LiveInputBatcher: Sendable, Equatable {
    public private(set) var pending: [LiveInputEvent] = []

    public init() {}

    /// Adds events; returns each batch that filled up, in order.
    public mutating func add(_ events: [LiveInputEvent]) -> [[LiveInputEvent]] {
        pending.append(contentsOf: events)
        var batches: [[LiveInputEvent]] = []
        while pending.count >= liveInputBatchLimit {
            batches.append(Array(pending.prefix(liveInputBatchLimit)))
            pending.removeFirst(liveInputBatchLimit)
        }
        return batches
    }

    /// Everything still waiting, as batches; empty when nothing waits.
    public mutating func flush() -> [[LiveInputEvent]] {
        let batches = liveInputBatches(pending)
        pending = []
        return batches
    }
}

/// Whether input may travel now: the engine lists the feature, a run is
/// named, and the engine last answered that the owner holds that run.
/// Input at any other time is dropped in the app, never sent to be refused.
public func liveInputAllowed(
    available: Bool, holder: LiveRunHolder?, holderRunID: String?, runID: String?
) -> Bool {
    available && runID != nil && holder == .owner && holderRunID == runID
}

/// Queued native callbacks belong to the run that installed their view.
func liveCaptureMatchesRun(capturedRunID: String, currentRunID: String?) -> Bool {
    capturedRunID == currentRunID
}

/// Whether the take-control buttons show: the feature is listed, a run is
/// named, and the owner does not already hold that run.
public func liveCanTakeControl(
    available: Bool, holder: LiveRunHolder?, holderRunID: String?, runID: String?
) -> Bool {
    available && runID != nil && !(holder == .owner && holderRunID == runID)
}

/// Where a picture of `imageSize` sits inside `bounds` when scaled to
/// fit, so capture covers the picture itself and not its letterbox.
/// Nil for an empty picture or empty bounds.
public func livePictureRect(imageSize: CGSize, in bounds: CGRect) -> CGRect? {
    guard imageSize.width > 0, imageSize.height > 0,
        bounds.width > 0, bounds.height > 0
    else { return nil }
    let scale = min(bounds.width / imageSize.width, bounds.height / imageSize.height)
    let size = CGSize(width: imageSize.width * scale, height: imageSize.height * scale)
    return CGRect(
        x: bounds.minX + (bounds.width - size.width) / 2,
        y: bounds.minY + (bounds.height - size.height) / 2,
        width: size.width,
        height: size.height
    )
}
