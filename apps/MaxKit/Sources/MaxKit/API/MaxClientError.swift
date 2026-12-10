import Foundation

/// Errors from the maxd API. HTTP failures carry the status code and the
/// response body so callers can show the engine's own reason.
public enum MaxClientError: Error, Equatable {
    case http(statusCode: Int, body: String)
    case invalidResponse
    /// The request URL for a route could not be built, so the call never left the app.
    case invalidURL(path: String)
    case decodingFailed(String)
    /// The event stream closed before a `done` or `error` event on every attempt.
    case streamEndedEarly(runID: String, lastEventID: String?)
}

extension MaxClientError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .http(let statusCode, let body):
            return "maxd returned HTTP \(statusCode): \(body)"
        case .invalidResponse:
            return "maxd returned a response that was not HTTP"
        case .invalidURL(let path):
            return "could not build the maxd request URL for \(path)"
        case .decodingFailed(let detail):
            return "could not decode the maxd response: \(detail)"
        case .streamEndedEarly(let runID, let lastEventID):
            return "the event stream of run \(runID) ended early after event \(lastEventID ?? "none")"
        }
    }
}

/// Whether the error is a transport failure reaching maxd, such as a refused
/// connection while maxd is stopped. HTTP and decoding failures are the engine
/// answering, not a lost connection.
public func isConnectionError(_ error: Error) -> Bool {
    error is URLError
}
