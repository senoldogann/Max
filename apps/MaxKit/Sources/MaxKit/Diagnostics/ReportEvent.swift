import Foundation

/// The connection states a problem report can name, matching the engine's
/// closed enum in `engine/src/maxd/problem_reports.py`.
public enum ReportConnection: String, Codable, Equatable, Sendable {
    case live
    case lost
    case staleToken = "stale_token"
    case unavailable
    case offline
    case needsUpdate = "needs_update"

    /// The report name for the chat's observed connection state.
    public init(_ state: ChatConnectionState) {
        switch state {
        case .live: self = .live
        case .lost: self = .lost
        case .staleToken: self = .staleToken
        case .updateNeeded: self = .needsUpdate
        }
    }
}

/// What happened to one run-event stream, matching the engine's enum.
public enum ReportStreamEvent: String, Codable, Equatable, Sendable {
    case connect
    case disconnect
    case reconnect
    case decodeFailure = "decode_failure"
}

/// One entry in the diagnostics trail a problem report carries.
///
/// The wire shape is the engine's: a `kind` discriminator, a UTC `at`, and
/// the fields of that kind, with the engine's length limits. Redaction
/// rule: `detail` and `reason` are fixed, code-chosen strings, never
/// message text, bodies, headers or tokens. Routes are templates such as
/// `v1/conversations/{id}`, never a concrete URL or query, and an `http`
/// event keeps the status and timing of a call, never its body.
public enum ReportEvent: Equatable, Sendable {
    case http(
        at: Date, method: String, route: String, status: Int, milliseconds: Double,
        errorCode: String?, requestID: UUID?
    )
    case stream(at: Date, event: ReportStreamEvent, detail: String)
    case connection(at: Date, from: ReportConnection, to: ReportConnection, reason: String)
    case decode(at: Date, type: String, codingPath: String)
    case screen(at: Date, screen: String)
    case poll(at: Date, route: String, status: Int, count: Int)

    /// When the event happened.
    public var at: Date {
        switch self {
        case .http(let at, _, _, _, _, _, _): return at
        case .stream(let at, _, _): return at
        case .connection(let at, _, _, _): return at
        case .decode(let at, _, _): return at
        case .screen(let at, _): return at
        case .poll(let at, _, _, _): return at
        }
    }

    /// The event with every field cut to the engine's limit, so a trail
    /// the client keeps is always a trail the engine accepts. A screen
    /// name outside the engine's pattern becomes `unknown` rather than
    /// failing the whole report later.
    public func bounded() -> ReportEvent {
        switch self {
        case .http(let at, let method, let route, let status, let ms, let errorCode, let id):
            return .http(
                at: at, method: String(method.prefix(16)), route: String(route.prefix(200)),
                status: status, milliseconds: max(0, ms),
                errorCode: errorCode.map { String($0.prefix(64)) }, requestID: id
            )
        case .stream(let at, let event, let detail):
            return .stream(at: at, event: event, detail: String(detail.prefix(200)))
        case .connection(let at, let from, let to, let reason):
            return .connection(
                at: at, from: from, to: to, reason: String(reason.prefix(200))
            )
        case .decode(let at, let type, let codingPath):
            return .decode(
                at: at, type: String(type.prefix(100)),
                codingPath: String(codingPath.prefix(300))
            )
        case .screen(let at, let screen):
            return .screen(at: at, screen: Self.boundedScreen(screen))
        case .poll(let at, let route, let status, let count):
            return .poll(
                at: at, route: String(route.prefix(200)), status: status,
                count: max(1, count)
            )
        }
    }

    /// A screen name the engine accepts (`^[a-z][a-z0-9_.]{0,63}$`), or
    /// `unknown` for anything else.
    private static func boundedScreen(_ screen: String) -> String {
        let name = String(screen.prefix(64))
        guard let first = name.first, first.isASCII, first.isLowercase, first.isLetter else {
            return "unknown"
        }
        let allowed = name.allSatisfy {
            ($0.isASCII && $0.isLowercase && $0.isLetter) || ($0.isASCII && $0.isNumber) || $0 == "_" || $0 == "."
        }
        return allowed ? name : "unknown"
    }
}

/// The ring after one more event, as a pure function: the last `limit`
/// events, oldest first. A successful poll that follows a `poll` event for
/// the same route and status folds into it, raising its count and keeping
/// the first poll's time, so the two-second version watch cannot push the
/// rest of the trail out of the ring.
public func appending(_ event: ReportEvent, to ring: [ReportEvent], limit: Int) -> [ReportEvent] {
    var next = ring
    if case .poll(_, let route, let status, let count) = event,
        (200..<300).contains(status),
        let last = next.last,
        case .poll(let firstAt, let lastRoute, let lastStatus, let lastCount) = last,
        lastRoute == route, lastStatus == status
    {
        next[next.count - 1] = .poll(
            at: firstAt, route: route, status: status, count: lastCount + count
        )
    } else {
        next.append(event)
    }
    return Array(next.suffix(max(0, limit)))
}

/// The route template for one concrete MaxClient path, as a pure function:
/// `v1/conversations/abc/messages` becomes `v1/conversations/{id}/messages`.
/// Every route MaxClient calls is listed, so an id, a memory file name or
/// a query value never reaches the trail; a path no template matches keeps
/// only its known literal segments and replaces the rest with `{id}`.
public func reportRouteTemplate(path: String) -> String {
    let clean = path.split(separator: "?", maxSplits: 1).first.map(String.init) ?? path
    let segments = clean.split(separator: "/").map(String.init)
    let templates: [[String]] = [
        ["v1", "health"], ["v1", "version"], ["v1", "permissions"],
        ["v1", "conversations"], ["v1", "conversations", "{id}"],
        ["v1", "conversations", "{id}", "messages"],
        ["v1", "approvals"], ["v1", "approvals", "{id}", "decision"],
        ["v1", "goals"], ["v1", "goals", "{id}"],
        ["v1", "schedules"], ["v1", "schedules", "{id}"],
        ["v1", "activity"], ["v1", "feed"], ["v1", "ideas"],
        ["v1", "ideas", "refresh"], ["v1", "ideas", "{id}", "accept"],
        ["v1", "ideas", "{id}", "dismiss"],
        ["v1", "memory", "{file}"],
        ["v1", "runs", "active"], ["v1", "runs", "stop"],
        ["v1", "runs", "{id}", "stop"], ["v1", "runs", "{id}", "events"],
        ["v1", "pairing"], ["v1", "pairing", "pending"],
        ["v1", "pairing", "pending", "{id}", "decision"],
        ["v1", "devices"], ["v1", "devices", "{id}"],
        ["v1", "reports", "{id}"],
    ]
    // The template with the most literal segments wins, so
    // `v1/ideas/refresh` is itself and not an idea id.
    var best: [String]?
    var bestLiterals = -1
    for template in templates where template.count == segments.count {
        var literals = 0
        var matches = true
        for (want, got) in zip(template, segments) {
            if want.hasPrefix("{") {
                continue
            }
            if want == got {
                literals += 1
            } else {
                matches = false
                break
            }
        }
        if matches, literals > bestLiterals {
            best = template
            bestLiterals = literals
        }
    }
    if let best {
        return best.joined(separator: "/")
    }
    let literals: Set<String> = [
        "v1", "health", "version", "permissions", "conversations", "messages",
        "approvals", "decision", "goals", "schedules", "activity", "feed",
        "ideas", "refresh", "accept", "dismiss", "memory", "runs", "active",
        "stop", "events", "pairing", "pending", "devices", "reports",
    ]
    return segments.map { literals.contains($0) ? $0 : "{id}" }.joined(separator: "/")
}

extension ReportEvent: Codable {
    private enum CodingKeys: String, CodingKey {
        case kind, at, method, route, status, ms, event, detail, from, to
        case reason, type, screen, count
        case errorCode = "error_code"
        case requestID = "request_id"
        case codingPath = "coding_path"
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .http(let at, let method, let route, let status, let ms, let errorCode, let id):
            try container.encode("http", forKey: .kind)
            try container.encode(Self.stamp(at), forKey: .at)
            try container.encode(method, forKey: .method)
            try container.encode(route, forKey: .route)
            try container.encode(status, forKey: .status)
            try container.encode(ms, forKey: .ms)
            try container.encode(errorCode, forKey: .errorCode)
            try container.encode(id?.uuidString.lowercased(), forKey: .requestID)
        case .stream(let at, let event, let detail):
            try container.encode("stream", forKey: .kind)
            try container.encode(Self.stamp(at), forKey: .at)
            try container.encode(event, forKey: .event)
            try container.encode(detail, forKey: .detail)
        case .connection(let at, let from, let to, let reason):
            try container.encode("connection", forKey: .kind)
            try container.encode(Self.stamp(at), forKey: .at)
            try container.encode(from, forKey: .from)
            try container.encode(to, forKey: .to)
            try container.encode(reason, forKey: .reason)
        case .decode(let at, let type, let codingPath):
            try container.encode("decode", forKey: .kind)
            try container.encode(Self.stamp(at), forKey: .at)
            try container.encode(type, forKey: .type)
            try container.encode(codingPath, forKey: .codingPath)
        case .screen(let at, let screen):
            try container.encode("screen", forKey: .kind)
            try container.encode(Self.stamp(at), forKey: .at)
            try container.encode(screen, forKey: .screen)
        case .poll(let at, let route, let status, let count):
            try container.encode("poll", forKey: .kind)
            try container.encode(Self.stamp(at), forKey: .at)
            try container.encode(route, forKey: .route)
            try container.encode(status, forKey: .status)
            try container.encode(count, forKey: .count)
        }
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let kind = try container.decode(String.self, forKey: .kind)
        let at = try Self.date(container.decode(String.self, forKey: .at))
        switch kind {
        case "http":
            self = .http(
                at: at,
                method: try container.decode(String.self, forKey: .method),
                route: try container.decode(String.self, forKey: .route),
                status: try container.decode(Int.self, forKey: .status),
                milliseconds: try container.decode(Double.self, forKey: .ms),
                errorCode: try container.decodeIfPresent(String.self, forKey: .errorCode),
                requestID: try container.decodeIfPresent(String.self, forKey: .requestID)
                    .flatMap(UUID.init(uuidString:))
            )
        case "stream":
            self = .stream(
                at: at,
                event: try container.decode(ReportStreamEvent.self, forKey: .event),
                detail: try container.decode(String.self, forKey: .detail)
            )
        case "connection":
            self = .connection(
                at: at,
                from: try container.decode(ReportConnection.self, forKey: .from),
                to: try container.decode(ReportConnection.self, forKey: .to),
                reason: try container.decode(String.self, forKey: .reason)
            )
        case "decode":
            self = .decode(
                at: at,
                type: try container.decode(String.self, forKey: .type),
                codingPath: try container.decode(String.self, forKey: .codingPath)
            )
        case "screen":
            self = .screen(
                at: at, screen: try container.decode(String.self, forKey: .screen)
            )
        case "poll":
            self = .poll(
                at: at,
                route: try container.decode(String.self, forKey: .route),
                status: try container.decode(Int.self, forKey: .status),
                count: try container.decode(Int.self, forKey: .count)
            )
        default:
            throw DecodingError.dataCorruptedError(
                forKey: .kind, in: container, debugDescription: "unknown report event kind"
            )
        }
    }

    /// One UTC stamp as the engine requires it: ISO 8601 with fractional
    /// seconds and a `Z`, never a local offset.
    private static func stamp(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        return formatter.string(from: date)
    }

    /// The date of one stamp, with or without fractional seconds.
    private static func date(_ stamp: String) throws -> Date {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = fractional.date(from: stamp) {
            return date
        }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        guard let date = plain.date(from: stamp) else {
            throw DecodingError.dataCorrupted(
                DecodingError.Context(
                    codingPath: [], debugDescription: "report event time is not ISO 8601 UTC"
                )
            )
        }
        return date
    }
}
