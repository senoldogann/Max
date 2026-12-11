#if os(macOS) || targetEnvironment(simulator)
import Foundation

/// Why the Mac app cannot reach Max on the same Mac, in the owner's words.
///
/// `ownerFacingErrorText(for:)` is worded for a phone talking to a Mac over
/// the tailnet ("make sure your Mac is awake"); on the Mac itself the same
/// failures mean Max has not started yet or stopped answering.
public enum LocalEngineProblem: Equatable, Sendable {
    /// There is no token to read yet: Max has not finished its first start.
    case notStartedYet
    /// Max did not answer on loopback, or answered too late.
    case notAnswering
    /// Anything else, already worded for the owner.
    case other(String)

    /// The sentence the not-running screen shows under its title.
    public var text: String {
        switch self {
        case .notStartedYet:
            return String(
                localized: "Max hasn’t started on this Mac yet. Try again in a moment.",
                table: "Errors", bundle: .module
            )
        case .notAnswering:
            return String(
                localized: "Max isn’t answering on this Mac. Try again in a moment. If it keeps happening, quit Max and open it again.",
                table: "Errors", bundle: .module
            )
        case .other(let text):
            return text
        }
    }
}

/// Sorts a failure of the Mac app's own connect into what it means to the owner.
public func localEngineProblem(for error: Error) -> LocalEngineProblem {
    if error is LocalDeviceTokenError {
        return .notStartedYet
    }
    switch ownerFacingFailure(for: error) {
    case .macNotAnswering, .timedOut:
        return .notAnswering
    default:
        return .other(ownerFacingErrorText(for: error))
    }
}
#endif
