import Foundation

/// The instant-commands switch as the engine resolved it (task 698):
/// `instant_commands` is 1 on, 0 off, the settings file's own form.
public struct InstantCommands: Decodable, Equatable, Sendable {
    public var instantCommands: Int

    public var isOn: Bool { instantCommands != 0 }

    enum CodingKeys: String, CodingKey {
        case instantCommands = "instant_commands"
    }
}

private struct InstantCommandsRequest: Encodable {
    var instantCommands: Int

    enum CodingKeys: String, CodingKey {
        case instantCommands = "instant_commands"
    }
}

/// The switch's routes: `GET` and `PUT /v1/settings/instant-commands`,
/// the one settings route a paired phone may call, so both apps show
/// the same switch. Guarded by the version answer's `message_source`
/// (task 691) and listed in `guarded-routes.json`: each method takes
/// the version answer and sends nothing unless it reports the flag.
/// A save writes the settings file and the engine restarts to apply
/// it, as every settings save does.
extension MaxClient {

    /// The switch as the running engine resolved it. Throws
    /// `EngineCapabilityMissing` without a request when `engine`
    /// does not report `message_source`.
    public func instantCommands(engine: VersionOut) async throws -> InstantCommands {
        try engine.requireMessageSource()
        return try await perform(.get, path: "v1/settings/instant-commands")
    }

    /// Turns the switch on or off and returns the saved answer; the
    /// engine stops after it and starts again with the new value.
    /// Throws `EngineCapabilityMissing` without a request when
    /// `engine` does not report `message_source`.
    public func setInstantCommands(
        _ on: Bool, engine: VersionOut
    ) async throws -> EngineSettingsSaved {
        try engine.requireMessageSource()
        return try await perform(
            .put, path: "v1/settings/instant-commands",
            body: InstantCommandsRequest(instantCommands: on ? 1 : 0)
        )
    }
}

/// The switch's words, shared by the iPhone card and the Mac pane.
public enum InstantCommandsCopy {
    public static var title: String {
        String(localized: "Instant commands", table: "Shared", bundle: .module)
    }

    public static var caption: String {
        String(
            localized: """
                Simple commands like “open Safari” run at once, without the model. \
                Your SOUL.md rules do not apply to them.
                """,
            table: "Shared", bundle: .module
        )
    }
}
