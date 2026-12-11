import Foundation

/// An enum the engine owns and may grow: a newer engine can send a raw
/// value this build does not know yet.
///
/// The value decodes into `unknown` instead of failing the response
/// that carries it, and encodes back as its original raw value, never
/// the literal string "unknown". Conforming types only map their known
/// values; the wire form comes from here.
public protocol OpenEnum: Codable, Equatable, Sendable {
    /// The known case for a raw value, or `.unknown` for anything else.
    init(rawValue: String)

    /// The wire value, so an unknown value round-trips unchanged.
    var rawValue: String { get }

    /// Whether the engine sent a value this build does not know yet.
    var isUnknown: Bool { get }
}

extension OpenEnum {
    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        self.init(rawValue: try container.decode(String.self))
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}
