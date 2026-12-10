import Foundation

/// Errors from the maxd API. HTTP failures carry the status code and the
/// response body so callers can show the engine's own reason.
public enum MaxClientError: Error, Equatable {
    case http(statusCode: Int, body: String)
    case invalidResponse
    /// The request URL for a route could not be built, so the call never left the app.
    case invalidURL(path: String)
    /// A response body did not decode. `detail` is the decoder's own
    /// message, as shown to the user; `codingPath` names the field that
    /// failed, such as `items[2].title_kind`, and `typeName` the type
    /// that field was expected to decode as. Both are empty when the
    /// decoder does not say.
    case decodingFailed(detail: String, codingPath: String, typeName: String)
    /// The event stream closed before a `done` or `error` event on every attempt.
    case streamEndedEarly(runID: String, lastEventID: String?)
}

extension MaxClientError {
    /// The decoding failure for one response body, keeping the field
    /// that failed instead of only the decoder's message.
    init(decoding error: Error) {
        let detail = error.localizedDescription
        guard let decodingError = error as? DecodingError else {
            self = .decodingFailed(
                detail: detail, codingPath: "",
                typeName: String(describing: type(of: error))
            )
            return
        }
        switch decodingError {
        case .typeMismatch(let type, let context),
            .valueNotFound(let type, let context):
            self = .decodingFailed(
                detail: detail,
                codingPath: Self.formatCodingPath(context.codingPath),
                typeName: String(describing: type)
            )
        case .keyNotFound(let key, let context):
            self = .decodingFailed(
                detail: detail,
                codingPath: Self.formatCodingPath(context.codingPath + [key]),
                typeName: ""
            )
        case .dataCorrupted(let context):
            self = .decodingFailed(
                detail: detail,
                codingPath: Self.formatCodingPath(context.codingPath),
                typeName: ""
            )
        @unknown default:
            self = .decodingFailed(detail: detail, codingPath: "", typeName: "")
        }
    }

    /// One coding path as `items[2].title_kind`: array indices in
    /// brackets, field names dot-joined.
    private static func formatCodingPath(_ path: [CodingKey]) -> String {
        var formatted = ""
        for key in path {
            if let index = key.intValue {
                formatted += "[\(index)]"
            } else {
                if !formatted.isEmpty {
                    formatted += "."
                }
                formatted += key.stringValue
            }
        }
        return formatted
    }
}

extension MaxClientError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .http(let statusCode, let body):
            return String(localized: "maxd returned HTTP \(statusCode): \(body)", bundle: .module)
        case .invalidResponse:
            return String(localized: "maxd returned a response that was not HTTP", bundle: .module)
        case .invalidURL(let path):
            return String(localized: "could not build the maxd request URL for \(path)", bundle: .module)
        case .decodingFailed(let detail, _, _):
            return String(localized: "could not decode the maxd response: \(detail)", bundle: .module)
        case .streamEndedEarly(let runID, let lastEventID):
            if let lastEventID {
                return String(localized: "the event stream of run \(runID) ended early after event \(lastEventID)", bundle: .module)
            }
            return String(localized: "the event stream of run \(runID) ended early", bundle: .module)
        }
    }
}

/// Whether the error is a transport failure reaching maxd, such as a refused
/// connection while maxd is stopped. HTTP and decoding failures are the engine
/// answering, not a lost connection.
public func isConnectionError(_ error: Error) -> Bool {
    error is URLError
}
