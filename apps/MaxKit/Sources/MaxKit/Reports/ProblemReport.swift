import Foundation

/// The platform a problem report was written on, matching the engine's
/// closed enum in `engine/src/maxd/problem_reports.py`.
public enum ReportPlatform: String, Codable, Equatable, Sendable {
    case ios
    case macos
}

/// The app root's connection, in the terms a problem report needs.
///
/// The roots themselves live in the app targets (`IOSConnection`,
/// `MacConnection`), so each root maps its own states onto these before
/// a report is built: a connected iOS root and a ready Mac root are
/// `usable`; the iOS `unavailable` and `offline` states and the Mac
/// `needsUpdate`, `unavailable` and `offline` states keep their names.
/// An unpaired iPhone has no engine to report to and is `unavailable`.
public enum ReportRootConnection: Equatable, Sendable {
    /// The root holds a client the engine may answer.
    case usable
    /// No usable client, and no cached chat to fall back on.
    case unavailable
    /// maxd did not answer; the chat shows its cached history.
    case offline
    /// The engine's API version does not match this app's.
    case needsUpdate
}

/// The `connection` value of a problem report, as a pure function of
/// the root state and the chat state.
///
/// A root that is not usable decides on its own: in those states there
/// is either no chat session or only the cached one, so a chat state
/// the caller still holds describes an older moment. A usable root
/// defers to the chat, which is where `live`, `lost` and `staleToken`
/// are observed; with no chat state yet, a usable root is `live`.
public func reportConnection(
    root: ReportRootConnection,
    chat: ChatConnectionState?
) -> ReportConnection {
    switch root {
    case .unavailable:
        return .unavailable
    case .offline:
        return .offline
    case .needsUpdate:
        return .needsUpdate
    case .usable:
        guard let chat else { return .live }
        return ReportConnection(chat)
    }
}

/// The `device_model` value of a problem report, as a pure function
/// of the two identifiers a device offers. On the Simulator the
/// utsname machine is the host architecture ("arm64"), so the
/// simulated model from `SIMULATOR_MODEL_IDENTIFIER` wins when it is
/// there; on a device that variable is absent and the utsname
/// machine (for example "iPhone18,2") is the model. An empty result
/// reads "unknown", and the value stays inside the report's 1-64
/// limit.
public func reportDeviceModel(
    simulatorModelIdentifier: String?, machine: String
) -> String {
    let model = simulatorModelIdentifier.flatMap {
        $0.isEmpty ? nil : $0
    } ?? machine
    return model.isEmpty ? "unknown" : String(model.prefix(64))
}

/// Whether a screen name matches the engine's pattern
/// `^[a-z][a-z0-9_.]{0,63}$`: a lowercase letter, then up to 63
/// lowercase letters, digits, underscores or dots.
public func isValidReportScreen(_ screen: String) -> Bool {
    guard (1...64).contains(screen.count), let first = screen.first,
        first.isASCII, first.isLowercase, first.isLetter
    else {
        return false
    }
    return screen.allSatisfy {
        ($0.isASCII && $0.isLowercase && $0.isLetter)
            || ($0.isASCII && $0.isNumber) || $0 == "_" || $0 == "."
    }
}

/// A problem report field outside the engine's contract. The field is
/// the wire name, so a caller can say exactly what the engine would
/// have refused instead of sending a report that earns a 422.
public enum ProblemReportError: Error, Equatable, Sendable {
    case invalidField(String)
}

/// One problem report, exactly as `docs/architecture/engine-api/reports.md` ("Problem
/// reports") and the engine's `ReportBody` specify it.
///
/// Construction validates every limit the engine enforces, and decoding
/// goes through the same validation, so a value of this type is a
/// report the engine accepts: a UUID v4 `id`, a 1–4000 character
/// `note`, 1–64 character version and device fields, an `apiVersion`
/// of at least 1, a `screen` matching `^[a-z][a-z0-9_.]{0,63}$`, at
/// most 200 events in each list (each already inside the engine's
/// per-field limits, together at most 64 KiB serialized), and a
/// screenshot that is a JPEG of at most 4 MiB when present.
public struct ProblemReport: Equatable, Sendable {
    public let id: UUID
    public let createdAt: Date
    public let note: String
    public let platform: ReportPlatform
    public let appVersion: String
    public let appBuild: String
    public let osVersion: String
    public let deviceModel: String
    public let apiVersion: Int
    public let connection: ReportConnection
    public let screen: String
    public let conversationID: String?
    public let events: [ReportEvent]
    public let previousSessionEvents: [ReportEvent]
    /// The screenshot as JPEG bytes; base64 on the wire.
    public let screenshotJPEG: Data?
    /// Typed MetricKit summaries, newest first, at most 7.
    public let appMetrics: [AppMetric]?

    public init(
        id: UUID,
        createdAt: Date,
        note: String,
        platform: ReportPlatform,
        appVersion: String,
        appBuild: String,
        osVersion: String,
        deviceModel: String,
        apiVersion: Int,
        connection: ReportConnection,
        screen: String,
        conversationID: String?,
        events: [ReportEvent],
        previousSessionEvents: [ReportEvent],
        screenshotJPEG: Data?,
        appMetrics: [AppMetric]? = nil
    ) throws {
        try Self.validate(
            id: id, note: note, appVersion: appVersion, appBuild: appBuild,
            osVersion: osVersion, deviceModel: deviceModel,
            apiVersion: apiVersion, screen: screen,
            conversationID: conversationID, events: events,
            previousSessionEvents: previousSessionEvents,
            screenshotJPEG: screenshotJPEG, appMetrics: appMetrics
        )
        self.id = id
        self.createdAt = createdAt
        self.note = note
        self.platform = platform
        self.appVersion = appVersion
        self.appBuild = appBuild
        self.osVersion = osVersion
        self.deviceModel = deviceModel
        self.apiVersion = apiVersion
        self.connection = connection
        self.screen = screen
        self.conversationID = conversationID
        self.events = events
        self.previousSessionEvents = previousSessionEvents
        self.screenshotJPEG = screenshotJPEG
        self.appMetrics = appMetrics
    }

    /// The same report with another screenshot, or none: the outbox
    /// stores the JPEG beside the JSON and joins them back on load.
    public func withScreenshot(_ screenshotJPEG: Data?) throws -> ProblemReport {
        try ProblemReport(
            id: id, createdAt: createdAt, note: note, platform: platform,
            appVersion: appVersion, appBuild: appBuild, osVersion: osVersion,
            deviceModel: deviceModel, apiVersion: apiVersion,
            connection: connection, screen: screen,
            conversationID: conversationID, events: events,
            previousSessionEvents: previousSessionEvents,
            screenshotJPEG: screenshotJPEG, appMetrics: appMetrics
        )
    }

    /// Drops `app_metrics` and `timing` events when the engine lacks `report_metrics`.
    public func strippedUnlessReportMetrics(_ supported: Bool) -> ProblemReport {
        guard !supported else { return self }
        func withoutTiming(_ events: [ReportEvent]) -> [ReportEvent] {
            events.filter { if case .timing = $0 { return false } else { return true } }
        }
        return (try? ProblemReport(
            id: id, createdAt: createdAt, note: note, platform: platform,
            appVersion: appVersion, appBuild: appBuild, osVersion: osVersion,
            deviceModel: deviceModel, apiVersion: apiVersion,
            connection: connection, screen: screen,
            conversationID: conversationID, events: withoutTiming(events),
            previousSessionEvents: withoutTiming(previousSessionEvents),
            screenshotJPEG: screenshotJPEG, appMetrics: nil
        )) ?? self
    }

    private static func validate(
        id: UUID,
        note: String,
        appVersion: String,
        appBuild: String,
        osVersion: String,
        deviceModel: String,
        apiVersion: Int,
        screen: String,
        conversationID: String?,
        events: [ReportEvent],
        previousSessionEvents: [ReportEvent],
        screenshotJPEG: Data?,
        appMetrics: [AppMetric]?
    ) throws {
        guard isUUIDv4(id) else { throw ProblemReportError.invalidField("id") }
        // Lengths are Unicode code points, as the engine counts them,
        // not grapheme clusters: a note of combining characters must
        // not pass here and earn a 422 there.
        guard (1...4000).contains(note.unicodeScalars.count) else {
            throw ProblemReportError.invalidField("note")
        }
        for (field, value) in [
            ("app_version", appVersion), ("app_build", appBuild),
            ("os_version", osVersion), ("device_model", deviceModel),
        ] where !(1...64).contains(value.unicodeScalars.count) {
            throw ProblemReportError.invalidField(field)
        }
        guard apiVersion >= 1 else {
            throw ProblemReportError.invalidField("api_version")
        }
        guard isValidReportScreen(screen) else {
            throw ProblemReportError.invalidField("screen")
        }
        if let conversationID, !(1...64).contains(conversationID.unicodeScalars.count) {
            throw ProblemReportError.invalidField("conversation_id")
        }
        try validateEvents(events, field: "events")
        try validateEvents(previousSessionEvents, field: "previous_session_events")
        guard eventBytes(events: events, previous: previousSessionEvents) <= 64 * 1024
        else {
            throw ProblemReportError.invalidField("events")
        }
        if let screenshotJPEG {
            guard screenshotJPEG.count <= 4 * 1024 * 1024,
                screenshotJPEG.starts(with: [0xFF, 0xD8, 0xFF])
            else {
                throw ProblemReportError.invalidField("screenshot_jpeg")
            }
        }
        if let appMetrics {
            guard appMetrics.count <= 7, appMetrics.allSatisfy(\.isWireValid) else {
                throw ProblemReportError.invalidField("app_metrics")
            }
        }
    }

    /// One event list inside the engine's limits: at most 200 events,
    /// each already bounded to its per-field limits (an unbounded event
    /// differs from its bounded form), and every `http` method a
    /// standard one and every `request_id` a UUID v4.
    private static func validateEvents(_ events: [ReportEvent], field: String) throws {
        guard events.count <= 200 else {
            throw ProblemReportError.invalidField(field)
        }
        let methods: Set<String> = [
            "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS",
            "TRACE", "CONNECT",
        ]
        for event in events {
            guard event == event.bounded() else {
                throw ProblemReportError.invalidField(field)
            }
            if case .http(_, let method, _, _, _, _, let requestID) = event {
                guard methods.contains(method),
                    requestID.map(isUUIDv4) ?? true
                else {
                    throw ProblemReportError.invalidField(field)
                }
            }
        }
    }

    /// The serialized size of both event lists together, with a
    /// margin per event for the engine's own formatting (its stamps
    /// carry microseconds and its floats a decimal point, where this
    /// encoder writes milliseconds and whole numbers bare), so a
    /// report that passes here is inside the engine's 64 KiB too.
    private static func eventBytes(events: [ReportEvent], previous: [ReportEvent]) -> Int {
        struct Lists: Encodable {
            let events: [ReportEvent]
            let previousSessionEvents: [ReportEvent]

            enum CodingKeys: String, CodingKey {
                case events
                case previousSessionEvents = "previous_session_events"
            }
        }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        let lists = Lists(events: events, previousSessionEvents: previous)
        let bytes = (try? encoder.encode(lists).count) ?? .max
        return bytes + 8 * (events.count + previous.count)
    }

    /// Whether the UUID is version 4 with the RFC variant, as the
    /// engine's `UUID4` requires.
    private static func isUUIDv4(_ id: UUID) -> Bool {
        let bytes = id.uuid
        return bytes.6 >> 4 == 4 && bytes.8 >> 6 == 0b10
    }
}
