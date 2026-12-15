import Foundation

/// One file setting of the engine's `settings.json`, as `GET /v1/settings`
/// returns it. The engine sends a string, a whole number, or null.
public enum EngineSettingValue: Decodable, Equatable, Sendable {
    case text(String)
    case number(Int)
    /// A JSON null: the setting is unset.
    case unset

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .unset
        } else if let text = try? container.decode(String.self) {
            self = .text(text)
        } else if let number = try? container.decode(Int.self) {
            self = .number(number)
        } else {
            throw DecodingError.dataCorruptedError(
                in: container, debugDescription: "not a settings value"
            )
        }
    }

    /// The text of a text setting, else nil.
    public var text: String? {
        if case .text(let value) = self { return value }
        return nil
    }

    /// The value of a whole-number setting, else nil.
    public var integer: Int? {
        if case .number(let value) = self { return value }
        return nil
    }
}

/// Where one running value came from: `MAX_*` in the environment, the
/// settings file, or the engine's default. A value from the environment
/// wins over the file, so the pane says the change is ignored.
public enum EngineSettingSource: Decodable, Equatable, Sendable {
    case environment
    case file
    case fallback
    case unknown(String)

    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        switch raw {
        case "env": self = .environment
        case "file": self = .file
        case "default": self = .fallback
        default: self = .unknown(raw)
        }
    }
}

/// Why the engine ignored its settings file. It never carries a value from
/// the file; `setting` names the key that failed, when one did.
public struct EngineSettingProblem: Decodable, Equatable, Sendable {
    public var path: String
    public var setting: String?
    public var reason: String

    public init(path: String, setting: String?, reason: String) {
        self.path = path
        self.setting = setting
        self.reason = reason
    }
}

/// The keys `settings.json` holds, from `engine/src/maxd/settings.py`.
/// `data_dir`, `log_dir`, `host`, `port` and every secret stay out of it.
public enum EngineSettingKey: String, CaseIterable, Sendable {
    case provider
    case opencodeGoModel = "opencode_go_model"
    case publicURL = "public_url"
    case tailnetPort = "tailnet_port"
    case apnsKeyID = "apns_key_id"
    case apnsTeamID = "apns_team_id"
    case apnsTopic = "apns_topic"
    case instantCommands = "instant_commands"
}

/// The provider `provider` may hold. `scripted` exists only under
/// `MAX_TEST_MODE=1`, so the pane never offers it.
public enum EngineProvider: String, CaseIterable, Codable, Sendable {
    case claudeSubscription = "claude-subscription"
    case opencodeGo = "opencode-go"
}

/// The engine's own defaults, so an unset value shows what maxd will use.
public enum EngineSettingDefaults {
    public static let provider = EngineProvider.claudeSubscription
    public static let opencodeGoModel = "glm-5.3-flash"
    public static let tailnetPort = 8771
    /// The engine refuses these ports for `tailnet_port`.
    public static let reservedTailnetPorts: Set<Int> = [443, 10000, 8770]
}

/// `GET /v1/settings`: every file setting, its value to show, its source and
/// any problem with the file. The APNs key id and team id arrive masked.
public struct EngineSettingsSnapshot: Decodable, Equatable, Sendable {
    public var values: [String: EngineSettingValue]
    public var sources: [String: EngineSettingSource]
    public var fileProblem: EngineSettingProblem?

    enum CodingKeys: String, CodingKey {
        case values
        case sources
        case fileProblem = "file_problem"
    }

    public init(
        values: [String: EngineSettingValue],
        sources: [String: EngineSettingSource] = [:],
        fileProblem: EngineSettingProblem? = nil
    ) {
        self.values = values
        self.sources = sources
        self.fileProblem = fileProblem
    }

    /// A text setting as the engine last resolved it, or "" when unset.
    public func text(_ key: EngineSettingKey) -> String {
        values[key.rawValue]?.text ?? ""
    }

    /// A whole-number setting as the engine last resolved it, or nil.
    public func integer(_ key: EngineSettingKey) -> Int? {
        values[key.rawValue]?.integer
    }

    /// Where a running value came from.
    public func source(_ key: EngineSettingKey) -> EngineSettingSource {
        sources[key.rawValue] ?? .unknown("")
    }
}

/// Why a value the owner typed cannot be sent. The words come from the
/// screen, so the rules stay testable without a catalog.
public enum EngineSettingsDraftProblem: Equatable, Sendable {
    /// The port field is empty.
    case portMissing
    /// The port field holds something other than digits.
    case portNotANumber
    /// The port is outside 1...65535.
    case portOutOfRange(Int)
    /// The engine reserves the port for another listener.
    case portReserved(Int)
    /// `public_url` is not the address `PairingLink` accepts.
    case publicURLNotTailnet
}

/// What the owner is editing in Settings → Engine.
///
/// The rules mirror `check_value` in `engine/src/maxd/settings.py`, except the
/// public address: the engine stores any text, but Max only shows one the
/// pairing link can use, so a phone never scans a URL that cannot work.
public struct EngineSettingsDraft: Equatable, Sendable {
    public var provider: EngineProvider
    /// The model `opencode-go` runs. Empty means the engine's default.
    public var opencodeModel: String
    /// The https address a paired iPhone reaches this Mac at. Empty means none.
    public var publicURL: String
    /// The port Tailscale forwards the phone's traffic to, as typed.
    public var tailnetPortText: String
    /// Simple commands run at once without the model (task 698).
    public var instantCommands: Bool

    public init(
        provider: EngineProvider = EngineSettingDefaults.provider,
        opencodeModel: String = "",
        publicURL: String = "",
        tailnetPortText: String = String(EngineSettingDefaults.tailnetPort),
        instantCommands: Bool = true
    ) {
        self.provider = provider
        self.opencodeModel = opencodeModel
        self.publicURL = publicURL
        self.tailnetPortText = tailnetPortText
        self.instantCommands = instantCommands
    }

    /// What the pane shows for the engine's current values.
    public init(snapshot: EngineSettingsSnapshot) {
        let rawProvider = snapshot.text(.provider)
        self.init(
            provider: EngineProvider(rawValue: rawProvider) ?? EngineSettingDefaults.provider,
            opencodeModel: snapshot.text(.opencodeGoModel),
            publicURL: snapshot.text(.publicURL),
            tailnetPortText: String(
                snapshot.integer(.tailnetPort) ?? EngineSettingDefaults.tailnetPort
            ),
            // Absent on an engine before the switch: its default is on.
            instantCommands: snapshot.integer(.instantCommands) != 0
        )
    }

    /// The port as a number, or nil when the field is not one.
    public var port: Int? {
        Int(tailnetPortText.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    /// Everything wrong with the draft, in the order the pane shows it.
    public var problems: [EngineSettingsDraftProblem] {
        var found: [EngineSettingsDraftProblem] = []
        let rawPort = tailnetPortText.trimmingCharacters(in: .whitespacesAndNewlines)
        if rawPort.isEmpty {
            found.append(.portMissing)
        } else if let port {
            if !(1...65535).contains(port) {
                found.append(.portOutOfRange(port))
            } else if EngineSettingDefaults.reservedTailnetPorts.contains(port) {
                found.append(.portReserved(port))
            }
        } else {
            found.append(.portNotANumber)
        }
        let address = publicURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if !address.isEmpty && tailnetBaseURL(address) == nil {
            found.append(.publicURLNotTailnet)
        }
        return found
    }

    /// True when the values can be sent to the engine.
    public var isValid: Bool { problems.isEmpty }

    /// The partial update for `PUT /v1/settings`: only the keys whose value
    /// differs from the engine's, so a save never rewrites another setting.
    /// Nil when the draft is invalid or nothing changed.
    public func request(
        comparedTo snapshot: EngineSettingsSnapshot?, restartNow: Bool = false
    ) -> EngineSettingsRequest? {
        guard isValid else { return nil }
        var request = EngineSettingsRequest(restartNow: restartNow)
        if EngineProvider(rawValue: snapshot?.text(.provider) ?? "") != provider {
            request.provider = provider.rawValue
        }
        let model = opencodeModel.trimmingCharacters(in: .whitespacesAndNewlines)
        // The model is OpenCode Go's alone, and its field is hidden for the
        // Claude provider: never send a value the owner cannot see.
        if provider == .opencodeGo, model != (snapshot?.text(.opencodeGoModel) ?? "") {
            request.opencodeGoModel = model
        }
        let address = publicURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if address != (snapshot?.text(.publicURL) ?? "") {
            request.publicURL = address
        }
        if let port, port != snapshot?.integer(.tailnetPort) {
            request.tailnetPort = port
        }
        // Only an engine that reports the switch takes the field: an
        // older one's settings body refuses unknown keys (task 698).
        if let reported = snapshot?.integer(.instantCommands),
           instantCommands != (reported != 0) {
            request.instantCommands = instantCommands ? 1 : 0
        }
        return request.isEmpty ? nil : request
    }
}

/// The body of `PUT /v1/settings`: a partial update. A nil key is absent
/// from the JSON, so the file keeps that setting as it is.
public struct EngineSettingsRequest: Encodable, Equatable, Sendable {
    public var provider: String?
    public var opencodeGoModel: String?
    public var publicURL: String?
    public var tailnetPort: Int?
    public var instantCommands: Int?
    /// Restart even while a task runs; the task stops.
    public var restartNow: Bool

    enum CodingKeys: String, CodingKey {
        case provider
        case opencodeGoModel = "opencode_go_model"
        case publicURL = "public_url"
        case tailnetPort = "tailnet_port"
        case instantCommands = "instant_commands"
        case restartNow = "restart_now"
    }

    public init(
        provider: String? = nil, opencodeGoModel: String? = nil, publicURL: String? = nil,
        tailnetPort: Int? = nil, instantCommands: Int? = nil, restartNow: Bool = false
    ) {
        self.provider = provider
        self.opencodeGoModel = opencodeGoModel
        self.publicURL = publicURL
        self.tailnetPort = tailnetPort
        self.instantCommands = instantCommands
        self.restartNow = restartNow
    }

    /// True when no setting changes, so there is nothing to save.
    public var isEmpty: Bool {
        provider == nil && opencodeGoModel == nil && publicURL == nil && tailnetPort == nil
            && instantCommands == nil
    }
}

/// The engine's answer to a save: it stops so launchd starts it again with
/// the new values, or (under `uv run maxd`) it only stops.
public struct EngineSettingsSaved: Decodable, Equatable, Sendable {
    public var restartFollows: Bool
    public var path: String

    enum CodingKeys: String, CodingKey {
        case restartFollows = "restart_follows"
        case path
    }
}

/// One value the engine refused, with its own reason.
public struct EngineSettingsRejection: Decodable, Equatable, Sendable {
    public var setting: String?
    public var reason: String

    public init(setting: String?, reason: String) {
        self.setting = setting
        self.reason = reason
    }
}

/// Why a save did not reach `settings.json`.
public enum EngineSettingsFailure: Equatable, Sendable {
    /// A task is running; the engine refuses unless the body sets
    /// `restart_now`, which stops that task.
    case runActive
    /// The engine's schema refused one or more values (422).
    case rejected([EngineSettingsRejection])
    /// Anything else, already said in the owner's words.
    case other(String)
}

/// The values a refused save names, from the engine's 422 body, or nil when
/// the body carries no problems.
public func engineSettingsRejections(from body: String) -> [EngineSettingsRejection]? {
    struct Envelope: Decodable {
        struct Detail: Decodable {
            let problems: [EngineSettingsRejection]
        }
        let detail: Detail
    }
    guard let data = body.data(using: .utf8),
        let envelope = try? JSONDecoder().decode(Envelope.self, from: data),
        !envelope.detail.problems.isEmpty
    else { return nil }
    return envelope.detail.problems
}

/// Maps a failed save to the pane's states: a running task asks first, a
/// refused value names itself, and everything else keeps the engine's words.
public func engineSettingsFailure(_ error: Error) -> EngineSettingsFailure {
    guard let clientError = error as? MaxClientError else {
        return .other(ownerFacingErrorText(for: error))
    }
    if case .http(let statusCode, let body) = clientError {
        if statusCode == 409 {
            return .runActive
        }
        if statusCode == 422, let rejections = engineSettingsRejections(from: body) {
            return .rejected(rejections)
        }
    }
    return .other(ownerFacingErrorText(for: error))
}
