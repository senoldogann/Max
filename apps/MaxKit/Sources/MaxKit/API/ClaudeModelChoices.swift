import Foundation

/// The picker's model choices (task 629): "Claude Code default" plus the
/// route's models, with no baked-in fallback list.
public enum ClaudeModelChoice {
    public static let defaultID = ""

    /// "Claude Code default": the picker's first choice and the text
    /// field's prompt on an older engine.
    public static var defaultLabel: String {
        String(localized: "Claude Code default", table: "ClaudeModels", bundle: .module)
    }

    public static var footerText: String {
        String(
            localized:
                "Empty keeps the model Claude Code picks. Max never switches to another model by itself: an unavailable one fails that run.",
            table: "ClaudeModels", bundle: .module
        )
    }

    /// The shared words of the Claude settings screen on both apps.
    public static var title: String {
        String(localized: "Claude settings title", table: "ClaudeModels", bundle: .module)
    }

    public static var modelLabel: String {
        String(localized: "Model", table: "ClaudeModels", bundle: .module)
    }

    public static var effortLabel: String {
        String(localized: "Effort", table: "ClaudeModels", bundle: .module)
    }

    public static var saveLabel: String {
        String(localized: "Save Claude choice", table: "ClaudeModels", bundle: .module)
    }

    public static var unavailableText: String {
        String(
            localized: "Update Max on the Mac to change the Claude model.",
            table: "ClaudeModels", bundle: .module
        )
    }

    public static func effortName(_ level: ClaudeEffort) -> String {
        switch level {
        case .default:
            return String(localized: "Effort default", table: "ClaudeModels", bundle: .module)
        case .low: return String(localized: "Low", table: "ClaudeModels", bundle: .module)
        case .medium:
            return String(localized: "Effort medium", table: "ClaudeModels", bundle: .module)
        case .high: return String(localized: "High", table: "ClaudeModels", bundle: .module)
        case .unknown(let raw): return raw
        }
    }

    /// The model's own efforts, or the standard levels for the default or
    /// a saved model the route does not name.
    public static func efforts(for modelID: String, in models: [ProviderModel]) -> [ClaudeEffort] {
        guard !modelID.isEmpty, let model = models.first(where: { $0.id == modelID }),
            !model.efforts.isEmpty else { return ClaudeEffort.offered }
        return model.efforts
    }

    /// Keeps an allowed effort; a model change otherwise starts at its first level.
    public static func effort(
        _ effort: ClaudeEffort, allowedBy efforts: [ClaudeEffort]
    ) -> ClaudeEffort {
        if efforts.isEmpty || efforts.contains(effort) { return effort }
        return efforts.first ?? .default
    }

    /// The hint beside a model's name in the owner's language; a newer
    /// engine's unknown hint stays as sent.
    public static func hintText(_ hint: String) -> String {
        switch hint {
        case "strongest":
            return String(localized: "Strongest", table: "ClaudeModels", bundle: .module)
        case "balanced":
            return String(localized: "Balanced", table: "ClaudeModels", bundle: .module)
        case "fastest":
            return String(localized: "Fastest", table: "ClaudeModels", bundle: .module)
        default: return hint
        }
    }

    public static func label(_ model: ProviderModel) -> String {
        let hint = hintText(model.hint)
        return hint.isEmpty ? model.displayName : "\(model.displayName) — \(hint)"
    }
}

/// A 502 from the model route shows the engine's reason; other failures use
/// the shared owner-facing copy. Never a silent fallback list.
public func providerModelsErrorText(for error: Error) -> String {
    struct Envelope: Decodable { let detail: String }
    if case MaxClientError.http(let statusCode, let body) = error, statusCode == 502,
        let data = body.data(using: .utf8),
        let envelope = try? JSONDecoder().decode(Envelope.self, from: data)
    {
        let reason = envelope.detail.trimmingCharacters(in: .whitespacesAndNewlines)
        if !reason.isEmpty { return reason }
    }
    return ownerFacingErrorText(for: error)
}
