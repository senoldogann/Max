import Foundation

/// How many views own a live stream: the chat card, the full sheet, or both.
/// Pure, so the rule that the stream stops only when the last owner leaves
/// is a unit test, not a hope.
public struct LiveStreamOwners: Sendable, Equatable {
    public private(set) var count = 0

    public init() {}

    /// One more owner; true when the stream must start (the first owner).
    public mutating func acquire() -> Bool {
        count += 1
        return count == 1
    }

    /// One fewer owner; true when the stream must stop (the last owner left).
    /// An extra release with no owners stops nothing.
    public mutating func release() -> Bool {
        guard count > 0 else { return false }
        count -= 1
        return count == 0
    }
}
