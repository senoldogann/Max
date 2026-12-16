import Foundation

/// Errors from the maxd API. HTTP failures carry the status code and the
/// response body so callers can show the engine's own reason.
public enum MaxClientError: Error, Equatable {
    case http(statusCode: Int, body: String)

    /// A reply from the requested maxd endpoint bearing its exact rejection marker.
    case deviceTokenRejected
    /// The engine answered 426: it no longer speaks this build's API
    /// version, so one side must update. The same state the version gate
    /// shows at connect; never retried, since the answer cannot change
    /// until the outdated side does. `body` is the engine's own detail,
    /// whose `api_version` names which side is behind.
    case updateNeeded(body: String)
    /// This device could not resolve the Mac's address, because Tailscale
    /// is off and its MagicDNS name (`*.ts.net`) has no answer. The app
    /// says which switch to turn on instead of showing the system's own
    /// message. Built by `tailnetUnreachableFailure(code:host:)`.
    case tailnetUnreachable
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
    /// A permission-policy call the caller can handle: a stale revision, a
    /// missing device proof, or an unknown category or choice. The engine's
    /// own code and readable message travel with it.
    case policy(PolicyFailure)
}

/// One refused permission-policy call, as the engine names it in its
/// `detail` object. Codes come from `docs/permissions.md`.
public struct PolicyFailure: Error, Equatable, Sendable {
    /// The reason behind the engine's code. `unexpected` is any other code.
    public enum Reason: String, Equatable, Sendable {
        case staleRevision = "stale_revision"
        case needsDeviceProof = "needs_device_proof"
        /// An allow from a device with no proof key, refused because
        /// another device of the owner has one (task 279).
        case needsDeviceKey = "needs_device_key"
        case unknownCategory = "unknown_category"
        case unknownChoice = "unknown_choice"
        case preconditionRequired = "precondition_required"
        case unknownSiteRule = "unknown_site_rule"
        case unexpected
    }

    public let statusCode: Int
    public let code: String
    public let message: String

    public init(statusCode: Int, code: String, message: String) {
        self.statusCode = statusCode
        self.code = code
        self.message = message
    }

    public var reason: Reason {
        Reason(rawValue: code) ?? .unexpected
    }

    /// The failure an error body carries, or nil when the body has no
    /// `detail` object with a code.
    init?(statusCode: Int, wire: Data) {
        struct Envelope: Decodable {
            struct Detail: Decodable {
                let code: String
                let error: String
            }
            let detail: Detail
        }
        guard let envelope = try? JSONDecoder().decode(Envelope.self, from: wire) else {
            return nil
        }
        self.init(
            statusCode: statusCode,
            code: envelope.detail.code,
            message: envelope.detail.error
        )
    }
}

extension MaxClientError {
    private struct DeviceRejectionEnvelope: Decodable {
        let detail: String
    }

    /// The shared REST and SSE interpretation of an HTTP failure. Only
    /// the requested endpoint's exact rejection can retire a pairing.
    static func httpError(
        response: HTTPURLResponse, body: String, requestedURL: URL?
    ) -> MaxClientError {
        let statusCode = response.statusCode
        if statusCode == 401, let requestedURL, response.url == requestedURL,
            response.value(forHTTPHeaderField: "WWW-Authenticate") == "Bearer",
            let envelope = try? JSONDecoder().decode(DeviceRejectionEnvelope.self, from: Data(body.utf8)),
            envelope.detail == "missing or invalid device token"
        {
            return .deviceTokenRejected
        }
        if statusCode == 426 {
            return .updateNeeded(body: body)
        }
        return .http(statusCode: statusCode, body: body)
    }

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
            return String(localized: "maxd returned HTTP \(statusCode): \(body)", table: "API", bundle: .module)
        case .deviceTokenRejected:
            return ownerFacingErrorText(for: self)
        case .updateNeeded(let body):
            // The side comes from the engine's version in the body: an
            // old engine asks for a Mac update, not an app update.
            return updateNeededMessage(
                side: updateNeededSide(body: body, client: .current)
            )
        case .tailnetUnreachable:
            return TailnetUnreachableCopy.body
        case .invalidResponse:
            return String(localized: "maxd returned a response that was not HTTP", table: "API", bundle: .module)
        case .invalidURL(let path):
            return String(localized: "could not build the maxd request URL for \(path)", table: "API", bundle: .module)
        case .decodingFailed(let detail, _, _):
            return String(localized: "could not decode the maxd response: \(detail)", table: "API", bundle: .module)
        case .streamEndedEarly(let runID, let lastEventID):
            if let lastEventID {
                return String(localized: "the event stream of run \(runID) ended early after event \(lastEventID)", table: "API", bundle: .module)
            }
            return String(localized: "the event stream of run \(runID) ended early", table: "API", bundle: .module)
        case .policy(let failure):
            return String(
                localized: "maxd refused the permission change (\(failure.code)): \(failure.message)",
                table: "PermissionPolicy",
                bundle: .module
            )
        }
    }
}

/// Whether the error is a failure reaching maxd, such as a refused
/// connection while maxd is stopped. A phone reaches maxd through
/// Tailscale serve, which answers 502 or 504 itself when maxd is down, so
/// those two count as a lost connection too. Other HTTP and decoding
/// failures are the engine answering, not a lost connection.
public func isConnectionError(_ error: Error) -> Bool {
    if let clientError = error as? MaxClientError {
        switch clientError {
        case .tailnetUnreachable:
            return true
        case .http(let statusCode, _):
            return statusCode == 502 || statusCode == 504
        default:
            return false
        }
    }
    return error is URLError
}
