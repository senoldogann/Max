import Foundation

/// The wire shape of a problem report, field for field as the
/// engine's `ReportBody` names them.
extension ProblemReport: Codable {
    /// The wire keys, plus `unknown` so decoding can refuse a key the
    /// engine would refuse: its model forbids extra fields, and a
    /// report file with one is not a report this client wrote.
    private enum CodingKeys: CodingKey {
        case id
        case createdAt
        case note
        case platform
        case appVersion
        case appBuild
        case osVersion
        case deviceModel
        case apiVersion
        case connection
        case screen
        case conversationID
        case events
        case previousSessionEvents
        case screenshotJPEG
        case unknown(String)

        init?(stringValue: String) {
            switch stringValue {
            case "id": self = .id
            case "created_at": self = .createdAt
            case "note": self = .note
            case "platform": self = .platform
            case "app_version": self = .appVersion
            case "app_build": self = .appBuild
            case "os_version": self = .osVersion
            case "device_model": self = .deviceModel
            case "api_version": self = .apiVersion
            case "connection": self = .connection
            case "screen": self = .screen
            case "conversation_id": self = .conversationID
            case "events": self = .events
            case "previous_session_events": self = .previousSessionEvents
            case "screenshot_jpeg": self = .screenshotJPEG
            default: self = .unknown(stringValue)
            }
        }

        var stringValue: String {
            switch self {
            case .id: return "id"
            case .createdAt: return "created_at"
            case .note: return "note"
            case .platform: return "platform"
            case .appVersion: return "app_version"
            case .appBuild: return "app_build"
            case .osVersion: return "os_version"
            case .deviceModel: return "device_model"
            case .apiVersion: return "api_version"
            case .connection: return "connection"
            case .screen: return "screen"
            case .conversationID: return "conversation_id"
            case .events: return "events"
            case .previousSessionEvents: return "previous_session_events"
            case .screenshotJPEG: return "screenshot_jpeg"
            case .unknown(let name): return name
            }
        }

        init?(intValue: Int) {
            return nil
        }

        var intValue: Int? {
            return nil
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(id.uuidString.lowercased(), forKey: .id)
        try container.encode(Self.stamp(createdAt), forKey: .createdAt)
        try container.encode(note, forKey: .note)
        try container.encode(platform, forKey: .platform)
        try container.encode(appVersion, forKey: .appVersion)
        try container.encode(appBuild, forKey: .appBuild)
        try container.encode(osVersion, forKey: .osVersion)
        try container.encode(deviceModel, forKey: .deviceModel)
        try container.encode(apiVersion, forKey: .apiVersion)
        try container.encode(connection, forKey: .connection)
        try container.encode(screen, forKey: .screen)
        try container.encode(conversationID, forKey: .conversationID)
        try container.encode(events, forKey: .events)
        try container.encode(previousSessionEvents, forKey: .previousSessionEvents)
        try container.encode(screenshotJPEG?.base64EncodedString(), forKey: .screenshotJPEG)
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        for key in container.allKeys {
            if case .unknown(let name) = key {
                throw ProblemReportError.invalidField(name)
            }
        }
        let idText = try container.decode(String.self, forKey: .id)
        guard let id = UUID(uuidString: idText) else {
            throw ProblemReportError.invalidField("id")
        }
        let screenshotText = try container.decodeIfPresent(
            String.self, forKey: .screenshotJPEG
        )
        var screenshot: Data?
        if let screenshotText {
            guard let data = Data(base64Encoded: screenshotText) else {
                throw ProblemReportError.invalidField("screenshot_jpeg")
            }
            screenshot = data
        }
        try self.init(
            id: id,
            createdAt: try Self.date(
                container.decode(String.self, forKey: .createdAt)
            ),
            note: try container.decode(String.self, forKey: .note),
            platform: try container.decode(ReportPlatform.self, forKey: .platform),
            appVersion: try container.decode(String.self, forKey: .appVersion),
            appBuild: try container.decode(String.self, forKey: .appBuild),
            osVersion: try container.decode(String.self, forKey: .osVersion),
            deviceModel: try container.decode(String.self, forKey: .deviceModel),
            apiVersion: try container.decode(Int.self, forKey: .apiVersion),
            connection: try container.decode(ReportConnection.self, forKey: .connection),
            screen: try container.decode(String.self, forKey: .screen),
            conversationID: try container.decodeIfPresent(
                String.self, forKey: .conversationID
            ),
            events: try container.decode([ReportEvent].self, forKey: .events),
            previousSessionEvents: try container.decode(
                [ReportEvent].self, forKey: .previousSessionEvents
            ),
            screenshotJPEG: screenshot
        )
    }

    /// One UTC stamp as the engine requires it: ISO 8601 with fractional
    /// seconds and a `Z`, never a local offset.
    private static func stamp(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        return formatter.string(from: date)
    }

    /// The date of one UTC stamp, with or without fractional seconds.
    /// A stamp with a non-zero offset is refused: the engine requires
    /// UTC, and a report file that names another zone is not one this
    /// client wrote.
    private static func date(_ stamp: String) throws -> Date {
        guard stamp.hasSuffix("Z") || stamp.hasSuffix("+00:00") else {
            throw ProblemReportError.invalidField("created_at")
        }
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = fractional.date(from: stamp) {
            return date
        }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        guard let date = plain.date(from: stamp) else {
            throw ProblemReportError.invalidField("created_at")
        }
        return date
    }
}
