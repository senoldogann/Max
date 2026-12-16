import Foundation

/// One model a provider lists through `GET /v1/providers/{provider_id}/models`.
///
/// `efforts` and `hint` are the engine's own table, never a list baked into
/// the app: the settings picker offers only the effort levels this model lists,
/// and shows the hint beside its display name.
public struct ProviderModel: Codable, Equatable, Hashable, Sendable, Identifiable {
    public var id: String
    public var displayName: String
    public var efforts: [ClaudeEffort]
    public var hint: String

    public init(id: String, displayName: String, efforts: [ClaudeEffort], hint: String) {
        self.id = id
        self.displayName = displayName
        self.efforts = efforts
        self.hint = hint
    }

    enum CodingKeys: String, CodingKey {
        case id
        case displayName = "display_name"
        case efforts
        case hint
    }
}
