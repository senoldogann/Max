import Foundation

/// What one memory document's last load left for its panel to show.
public struct MemoryLoadState: Equatable, Sendable {
    public var hasDocument: Bool
    public var issue: String?
    public var working: Bool
    /// The engine is too old to serve this document (IDENTITY.md before task 540).
    public var unsupported: Bool

    public init(hasDocument: Bool, issue: String?, working: Bool, unsupported: Bool) {
        self.hasDocument = hasDocument
        self.issue = issue
        self.working = working
        self.unsupported = unsupported
    }
}

/// The failure the Identity, Soul and Memory panel shows, or nil when no load failed.
///
/// The first file, in panel order, that has nothing to show and a load error. A file the
/// engine is too old to serve is not a failure: its "update Max" notice stays on its own card
/// and never stands in for another file's real error (review-423). Shared by the iPhone
/// profile segment and the Mac inspector, so both show the same reason.
public func memoryLoadFailure(_ states: [MemoryLoadState]) -> String? {
    states.first { !$0.unsupported && !$0.hasDocument && $0.issue != nil && !$0.working }?.issue
}

extension MemoryDocumentSession {
    /// This session's load outcome, for `memoryLoadFailure`.
    public var loadState: MemoryLoadState {
        MemoryLoadState(
            hasDocument: document != nil, issue: issue, working: working, unsupported: unsupported
        )
    }
}
