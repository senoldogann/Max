import Foundation

/// Where a sent message came from, as the create body declares it in
/// `source` (tasks 691 and 698). The engine runs a simple command at
/// once, without a model turn, only for `composer` and `dictation`;
/// every other source reaches the normal provider. A build sends the
/// field only when the version answer's `message_source` is true: an
/// older engine refuses unknown fields.
public enum MessageSource: String, Codable, Equatable, Sendable, CaseIterable {
    /// Typed in the composer and sent by the owner.
    case composer
    /// Dictated into the composer, then sent by the owner.
    case dictation
    /// Spoken in live voice.
    case voice
    /// Siri, Shortcuts or a `max://ask` link.
    case intent
    /// The share extension.
    case share
}
