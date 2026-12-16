import Foundation

/// The catalog table the permission-policy words live in:
/// `PermissionPolicy.xcstrings`, so these rows stay together instead of
/// growing the shared `Localizable.xcstrings`.
package let permissionPolicyTable = "PermissionPolicy"

/// One enforced permission row, as the engine's wire catalog names it.
///
/// The set is the eight IDs from `docs/permissions.md`, in catalog order.
/// An ID this build does not know keeps its raw string, so a newer engine
/// still lists its rows; it is never folded into one of the eight.
public enum PolicyCategoryID: Hashable, Sendable {
    case webBrowsing
    case desktopControl
    case memory
    case payment
    case send
    case delete
    case systemSettings
    case runCommands
    case unknown(String)

    /// The engine's catalog order: the order the rows show in.
    public static let catalogOrder: [PolicyCategoryID] = [
        .webBrowsing, .desktopControl, .memory, .payment, .send, .delete, .systemSettings,
        .runCommands,
    ]

    public var rawValue: String {
        switch self {
        case .webBrowsing: return "web_browsing"
        case .desktopControl: return "desktop_control"
        case .memory: return "memory"
        case .payment: return "payment"
        case .send: return "send"
        case .delete: return "delete"
        case .systemSettings: return "system_settings"
        case .runCommands: return "run_commands"
        case .unknown(let raw): return raw
        }
    }

    public init(rawValue: String) {
        switch rawValue {
        case "web_browsing": self = .webBrowsing
        case "desktop_control": self = .desktopControl
        case "memory": self = .memory
        case "payment": self = .payment
        case "send": self = .send
        case "delete": self = .delete
        case "system_settings": self = .systemSettings
        case "run_commands": self = .runCommands
        default: self = .unknown(rawValue)
        }
    }

    /// Whether the engine sent a category this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }

    /// Ask Risky inherits Ask for these five; the other three inherit Allow.
    public var isRisky: Bool {
        switch self {
        case .payment, .send, .delete, .systemSettings, .runCommands: return true
        case .webBrowsing, .desktopControl, .memory, .unknown: return false
        }
    }
}

extension PolicyCategoryID: Decodable {
    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self.init(rawValue: raw)
    }
}

/// One category's stored choice. `invalid` is what a corrupt or unknown
/// stored value reads as, and it fails closed.
public enum PolicyChoice: String, CaseIterable, Hashable, Sendable {
    case inherit
    case allow
    case ask
    case block
    case invalid

    /// The choice as `PATCH` sends it. `invalid` is never sent back: the
    /// engine never stored it, and a raw value it did not send would fail.
    public var wireValue: String? {
        switch self {
        case .inherit: return "inherit"
        case .allow: return "allow"
        case .ask: return "ask"
        case .block: return "block"
        case .invalid: return nil
        }
    }
}

extension PolicyChoice: Decodable {
    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = PolicyChoice(rawValue: raw) ?? .invalid
    }
}

/// What a category resolves to in one approval mode.
public enum PolicyEffect: String, CaseIterable, Hashable, Sendable {
    case allow
    case ask
    case block

    /// Higher is stricter: Block beats Ask, which beats Allow.
    public var strictness: Int {
        switch self {
        case .allow: return 0
        case .ask: return 1
        case .block: return 2
        }
    }
}

extension PolicyEffect: Decodable {
    /// An effect this build does not know fails closed as Block, so a newer
    /// engine can never widen what runs.
    public init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = PolicyEffect(rawValue: raw) ?? .block
    }
}

/// The two approval modes a category resolves in.
public enum PolicyMode: Hashable, Sendable, CaseIterable {
    case askRisky
    case fullAuto
}

/// One category's effective effect in each mode, as the engine computes it.
public struct PolicyEffects: Decodable, Equatable, Sendable {
    public let askRisky: PolicyEffect
    public let fullAuto: PolicyEffect

    public init(askRisky: PolicyEffect, fullAuto: PolicyEffect) {
        self.askRisky = askRisky
        self.fullAuto = fullAuto
    }

    enum CodingKeys: String, CodingKey {
        case askRisky = "ask_risky"
        case fullAuto = "full_auto"
    }

    public func effect(for mode: PolicyMode) -> PolicyEffect {
        switch mode {
        case .askRisky: return askRisky
        case .fullAuto: return fullAuto
        }
    }

    /// A missing mode fails closed as Block, never as Allow.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        askRisky = (try? container.decode(PolicyEffect.self, forKey: .askRisky)) ?? .block
        fullAuto = (try? container.decode(PolicyEffect.self, forKey: .fullAuto)) ?? .block
    }
}

/// One row of `GET /v1/policy`.
public struct PolicyCategory: Decodable, Equatable, Sendable {
    public let id: PolicyCategoryID
    public let choice: PolicyChoice
    public let effective: PolicyEffects

    public init(id: PolicyCategoryID, choice: PolicyChoice, effective: PolicyEffects) {
        self.id = id
        self.choice = choice
        self.effective = effective
    }
}

/// One stored "always allow this site" rule (task 246): Web browsing
/// on this exact scheme and host runs without a card, no wildcard.
public struct SiteRule: Decodable, Equatable, Hashable, Sendable {
    public let scheme: String
    public let host: String

    public init(scheme: String, host: String) {
        self.scheme = scheme
        self.host = host
    }

    /// The rule as the owner reads it, e.g. `https://example.com`.
    public var site: String { "\(scheme)://\(host)" }
}

/// The whole policy, with the revision a change must match.
public struct PermissionPolicy: Decodable, Equatable, Sendable {
    public let revision: Int
    public let categories: [PolicyCategory]
    /// Stored per-site Web rules, host order; empty from an older engine.
    public let siteRules: [SiteRule]
    /// The Never ask mode (task 830): while on, every ask runs as Allow
    /// and Block still blocks. The engine omits the field while off, and
    /// an older engine never sends it, so absent reads as off. The
    /// per-category `effective` results keep reporting the stored
    /// choices without the override; the apps render the override.
    public let neverAsk: Bool

    public init(
        revision: Int, categories: [PolicyCategory], siteRules: [SiteRule] = [],
        neverAsk: Bool = false
    ) {
        self.revision = revision
        self.categories = categories
        self.siteRules = siteRules
        self.neverAsk = neverAsk
    }

    enum CodingKeys: String, CodingKey {
        case revision, categories
        case siteRules = "site_rules"
        case neverAsk = "never_ask"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        revision = try container.decode(Int.self, forKey: .revision)
        categories = try container.decode([PolicyCategory].self, forKey: .categories)
        siteRules = try container.decodeIfPresent([SiteRule].self, forKey: .siteRules) ?? []
        neverAsk = try container.decodeIfPresent(Bool.self, forKey: .neverAsk) ?? false
    }

    /// The row for one ID, if the engine listed it.
    public func category(_ id: PolicyCategoryID) -> PolicyCategory? {
        categories.first { $0.id == id }
    }
}
