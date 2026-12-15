import Foundation

/// A one-time pairing code from `POST /v1/pairing`, as maxd returns it.
///
/// `url` is the public tailnet address the phone should reach, or nil when
/// maxd has none configured (`MAX_PUBLIC_URL` unset). The code itself is a
/// secret until it is exchanged: it is never logged.
public struct PairingCode: Codable, Equatable, Sendable {
    public var code: String
    public var expiresAt: String
    public var url: String?

    public init(code: String, expiresAt: String, url: String?) {
        self.code = code
        self.expiresAt = expiresAt
        self.url = url
    }

    enum CodingKeys: String, CodingKey {
        case code
        case expiresAt = "expires_at"
        case url
    }
}

/// One device waiting for the owner to confirm pairing, from
/// `GET /v1/pairing/pending`.
///
/// The name is whatever the device called itself, so it is shown verbatim
/// and never used as a localization key or as identity. The Tailscale login
/// is nil when maxd could not read one for the exchange. `expiresAt` is when
/// maxd revokes the device unless the owner answers; an unreadable date
/// fails decoding instead of guessing a deadline. `proofKey` is whether the
/// device sent a proof key with the exchange, so it can approve permission
/// changes once paired; false from an older engine.
public struct PendingDevice: Decodable, Hashable, Sendable, Identifiable {
    public var id: Int
    public var name: String
    public var tailscaleLogin: String?
    public var createdAt: String
    public var expiresAt: Date
    public var proofKey: Bool

    public init(
        id: Int, name: String, tailscaleLogin: String?, createdAt: String,
        expiresAt: Date, proofKey: Bool = false
    ) {
        self.id = id
        self.name = name
        self.tailscaleLogin = tailscaleLogin
        self.createdAt = createdAt
        self.expiresAt = expiresAt
        self.proofKey = proofKey
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        name = try container.decode(String.self, forKey: .name)
        tailscaleLogin = try container.decodeIfPresent(String.self, forKey: .tailscaleLogin)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        let rawExpiry = try container.decode(String.self, forKey: .expiresAt)
        do {
            expiresAt = try isoDate(rawExpiry)
        } catch {
            throw DecodingError.dataCorruptedError(
                forKey: .expiresAt, in: container,
                debugDescription: "expires_at is not an ISO 8601 date: \(rawExpiry)"
            )
        }
        proofKey = try container.decodeIfPresent(Bool.self, forKey: .proofKey) ?? false
    }

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case tailscaleLogin = "tailscale_login"
        case createdAt = "created_at"
        case expiresAt = "expires_at"
        case proofKey = "proof_key"
    }
}

/// How a device got its token: created on this Mac, or paired from elsewhere.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead of
/// failing the whole devices list, so the row still shows.
public enum DeviceKind: OpenEnum {
    case local
    case paired
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "local": self = .local
        case "paired": self = .paired
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .local: return "local"
        case .paired: return "paired"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One device that can use Max, from `GET /v1/devices`.
///
/// `lastSeenAt` is nil for a device maxd has not seen since it paired.
/// `current` marks the device this app is talking as. `proofKey` is
/// whether the device holds an enrolled proof key, so it can approve
/// permission changes; false from an older engine.
public struct Device: Codable, Equatable, Sendable, Identifiable {
    public var id: Int
    public var name: String
    public var kind: DeviceKind
    public var createdAt: String
    public var lastSeenAt: String?
    public var current: Bool
    public var proofKey: Bool

    public init(
        id: Int,
        name: String,
        kind: DeviceKind,
        createdAt: String,
        lastSeenAt: String?,
        current: Bool,
        proofKey: Bool = false
    ) {
        self.id = id
        self.name = name
        self.kind = kind
        self.createdAt = createdAt
        self.lastSeenAt = lastSeenAt
        self.current = current
        self.proofKey = proofKey
    }

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case kind
        case createdAt = "created_at"
        case lastSeenAt = "last_seen_at"
        case current
        case proofKey = "proof_key"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        name = try container.decode(String.self, forKey: .name)
        kind = try container.decode(DeviceKind.self, forKey: .kind)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        lastSeenAt = try container.decodeIfPresent(String.self, forKey: .lastSeenAt)
        current = try container.decode(Bool.self, forKey: .current)
        proofKey = try container.decodeIfPresent(Bool.self, forKey: .proofKey) ?? false
    }
}

/// The QR payload the phone scans: `max://pair?url=<percent-encoded>&code=<code>`.
///
/// Only an https address on a `*.ts.net` host is accepted: the code is a
/// bearer secret until it is exchanged, so it must never be pointed at an
/// arbitrary host. Anything else, and an empty code, returns nil.
public func pairingURL(url: String, code: String) -> String? {
    guard !code.isEmpty,
        let components = URLComponents(string: url),
        components.scheme == "https",
        components.user == nil,
        components.password == nil,
        let host = components.host?.lowercased(),
        host.hasSuffix(".ts.net"),
        host != ".ts.net"
    else {
        return nil
    }
    return "max://pair?url=\(percentEncoded(url))&code=\(percentEncoded(code))"
}

/// Percent-encodes every byte outside the unreserved set, so the payload's
/// query values survive the scan exactly as maxd sent them.
private func percentEncoded(_ value: String) -> String {
    var allowed = CharacterSet.alphanumerics
    allowed.insert(charactersIn: "-._~")
    return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
}

/// The countdown under the QR code: "Expires in 4:32", then "Code expired".
///
/// The remaining time rounds up, so the last second still reads 0:01 and
/// 0:00 never shows next to a code that still works.
public func pairingCountdownText(expiresAt: Date, now: Date, locale: Locale) -> String {
    let remaining = expiresAt.timeIntervalSince(now)
    guard remaining > 0 else {
        return String(
            localized: LocalizedStringResource("Code expired", table: "Pairing", locale: locale, bundle: .module)
        )
    }
    let seconds = Int(remaining.rounded(.up))
    let clock = String(format: "%d:%02d", seconds / 60, seconds % 60)
    return String(
        localized: LocalizedStringResource(
            "Expires in \(clock)", table: "Pairing", locale: locale, bundle: .module
        )
    )
}

/// When a pairing code expires, or nil when maxd sent a time that does
/// not parse, so the sheet shows no countdown instead of a wrong one.
public func pairingCodeExpiryDate(_ code: PairingCode) -> Date? {
    try? isoDate(code.expiresAt)
}

/// True once a pairing code's expiry has passed, or its time does not parse:
/// a code the app cannot date is not shown as live.
public func pairingCodeIsExpired(_ code: PairingCode, now: Date) -> Bool {
    guard let expiresAt = pairingCodeExpiryDate(code) else { return true }
    return expiresAt <= now
}

/// How one device row draws itself: the device's own name, the kind words,
/// the last-seen words, whether this is the device in hand, the glyph, and
/// whether Revoke may be offered for it. `canApprove` is whether the device
/// holds a proof key, so it can approve permission changes.
public struct DeviceRowPresentation: Equatable, Sendable {
    public var nameText: String
    public var kindText: String
    public var lastSeenText: String
    public var isCurrent: Bool
    public var icon: MaxIcon
    public var canRevoke: Bool
    public var canApprove: Bool

    public init(
        nameText: String, kindText: String, lastSeenText: String, isCurrent: Bool,
        icon: MaxIcon, canRevoke: Bool, canApprove: Bool = false
    ) {
        self.nameText = nameText
        self.kindText = kindText
        self.lastSeenText = lastSeenText
        self.isCurrent = isCurrent
        self.icon = icon
        self.canRevoke = canRevoke
        self.canApprove = canApprove
    }

    /// The line under the name: "This device · Paired device · 5 min ago",
    /// with the this-device mark only on the device in hand. The words are
    /// passed in already localized, so this stays a pure join.
    public func subtitleText(thisDeviceText: String) -> String {
        let parts = isCurrent ? [thisDeviceText, kindText, lastSeenText] : [kindText, lastSeenText]
        return parts.joined(separator: " · ")
    }
}

/// The name a rename may store, or nil when it may not: trimmed, 1 to 60
/// characters, matching what maxd accepts on `PATCH /v1/devices/{id}`.
public func deviceRenameName(_ value: String) -> String? {
    let name = value.trimmingCharacters(in: .whitespacesAndNewlines)
    guard (1...60).contains(name.count) else { return nil }
    return name
}

/// The presentation of one device row. The local device reads "This Mac"
/// and cannot be revoked; a paired device shows when maxd last saw it.
public func deviceRowPresentation(
    for device: Device, now: Date, calendar: Calendar, locale: Locale
) -> DeviceRowPresentation {
    let lastSeenText: String
    if let lastSeenAt = device.lastSeenAt, let date = try? isoDate(lastSeenAt) {
        lastSeenText = relativeTimeText(date, now: now, calendar: calendar, locale: locale)
    } else {
        lastSeenText = String(
            localized: LocalizedStringResource("Never seen", table: "Pairing", locale: locale, bundle: .module)
        )
    }
    switch device.kind {
    case .local:
        return DeviceRowPresentation(
            nameText: device.name,
            kindText: String(
                localized: LocalizedStringResource("This Mac", table: "Pairing", locale: locale, bundle: .module)
            ),
            lastSeenText: lastSeenText,
            isCurrent: device.current,
            icon: .laptop,
            canRevoke: false,
            canApprove: device.proofKey
        )
    case .paired:
        return DeviceRowPresentation(
            nameText: device.name,
            kindText: String(
                localized: LocalizedStringResource(
                    "Paired device", table: "Pairing", locale: locale, bundle: .module
                )
            ),
            lastSeenText: lastSeenText,
            isCurrent: device.current,
            icon: .smartphone,
            canRevoke: true,
            canApprove: device.proofKey
        )
    case .unknown:
        return DeviceRowPresentation(
            nameText: device.name,
            kindText: String(
                localized: LocalizedStringResource(
                    "Paired device", table: "Pairing", locale: locale, bundle: .module
                )
            ),
            lastSeenText: lastSeenText,
            isCurrent: device.current,
            icon: .smartphone,
            canRevoke: true
        )
    }
}
