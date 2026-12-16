import Foundation

/// `GET` and `PUT /v1/settings/claude-choice` (task 629): the one Claude
/// setting a paired phone may read and write. The route accepts only
/// `claude_model` and `claude_effort`; the Mac's `/v1/settings` routes stay
/// local to the Mac listener. Guarded by `claude_choice_phone` and listed in
/// `guarded-routes.json`: an older engine throws `EngineCapabilityMissing`
/// before any request is built.
extension MaxClient {

    /// The running Claude model and effort. Throws `EngineCapabilityMissing`
    /// without a request when `engine` does not report `claude_choice_phone`.
    public func claudeChoice(engine: VersionOut) async throws -> EngineSettings {
        try engine.require(.claudeChoicePhone)
        let out: ClaudeChoiceOut = try await perform(.get, path: "v1/settings/claude-choice")
        return out.settings
    }

    /// Saves the Claude model and effort and returns the saved answer; the
    /// engine restarts to apply it. Throws `EngineCapabilityMissing` without
    /// a request when `engine` does not report `claude_choice_phone`.
    public func saveClaudeChoice(
        _ settings: EngineSettings, engine: VersionOut
    ) async throws -> EngineSettings {
        try engine.require(.claudeChoicePhone)
        let out: ClaudeChoiceOut = try await perform(
            .put, path: "v1/settings/claude-choice",
            body: EngineSettingsBody(
                claudeModel: settings.claudeModel, claudeEffort: settings.claudeEffort.rawValue
            )
        )
        return out.settings
    }
}
