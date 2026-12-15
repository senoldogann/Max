import Foundation

/// Why an App Intent could not finish.
public enum MaxIntentError: LocalizedError, Equatable {
    /// The intent ran with no question in it.
    case emptyQuestion

    public var errorDescription: String? {
        switch self {
        case .emptyQuestion:
            return String(localized: "Type a question for Max.", table: "Intents", bundle: .module)
        }
    }
}
