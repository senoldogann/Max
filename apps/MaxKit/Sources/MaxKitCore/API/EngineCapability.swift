import Foundation

/// A guarded route was asked for against an engine whose version answer does
/// not report the route's capability, so the client sent no request.
///
/// Every route in `Resources/guarded-routes.json` is reached through one
/// client method that checks the capability before it builds the request
/// (task 526). The engine's contract gate excuses such a route, added at the
/// same API version, only because of that check; `GuardedRoutesTests` proves
/// it per entry.
public struct EngineCapabilityMissing: Error, Equatable, Sendable {
    /// The capability's name on `GET /v1/version`, as the list spells it.
    public let capability: String

    public init(capability: String) {
        self.capability = capability
    }
}

extension VersionOut {
    /// Throws unless this version answer lists `feature`. A guarded route's
    /// client method calls it first, before any request is built.
    package func require(_ feature: EngineFeature) throws {
        guard supports(feature) else {
            throw EngineCapabilityMissing(capability: feature.rawValue)
        }
    }

    /// Throws unless this version answer reports `message_source`
    /// (task 691), the boolean capability the instant-commands routes
    /// are guarded by (task 698).
    package func requireMessageSource() throws {
        guard messageSource == true else {
            throw EngineCapabilityMissing(capability: "message_source")
        }
    }
}
