import Foundation

/// A parsed `max://pair?url=<https tailnet url>&code=<one-time code>` link,
/// scanned from the Mac's QR code or pasted on the iPhone.
public struct PairingLink: Equatable, Sendable {
    /// The maxd base URL the code is exchanged against.
    public var baseURL: URL
    /// The one-time pairing code. Never logged.
    public var code: String

    public init(baseURL: URL, code: String) {
        self.baseURL = baseURL
        self.code = code
    }

    /// The host shown to the owner before any request is made.
    public var host: String {
        baseURL.host() ?? ""
    }
}

/// Parses a pairing link, or returns nil when it is not one.
///
/// The embedded URL must be https on a `*.ts.net` host with no user or
/// password, the same rule the Mac's `pairingURL` builder enforces, so a
/// scanned or pasted link can never point the exchange at another server.
public func parsePairingLink(_ text: String) -> PairingLink? {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard let components = URLComponents(string: trimmed),
        components.scheme == "max",
        components.host == "pair",
        let items = components.queryItems,
        let urlText = items.first(where: { $0.name == "url" })?.value,
        let code = items.first(where: { $0.name == "code" })?.value,
        !code.isEmpty,
        let baseURL = tailnetBaseURL(urlText)
    else { return nil }
    return PairingLink(baseURL: baseURL, code: code)
}

/// The URL when it is https on a `*.ts.net` host with no credentials, else nil.
public func tailnetBaseURL(_ text: String) -> URL? {
    guard let components = URLComponents(string: text),
        components.scheme == "https",
        components.user == nil,
        components.password == nil,
        let host = components.host?.lowercased(),
        host.hasSuffix(".ts.net"),
        host != ".ts.net",
        let url = components.url
    else { return nil }
    return url
}

/// The engine's answer to a pairing exchange: a device that stays pending
/// until the Mac's owner approves it. The token is never logged.
public struct PairingExchangeResult: Codable, Equatable, Sendable {
    public var deviceID: Int
    public var token: String
    public var status: String

    enum CodingKeys: String, CodingKey {
        case deviceID = "device_id"
        case token
        case status
    }

    public init(deviceID: Int, token: String, status: String) {
        self.deviceID = deviceID
        self.token = token
        self.status = status
    }
}

private struct PairingExchangeRequest: Encodable {
    var code: String
    var deviceName: String
    /// The device-proof public key (DER SPKI, base64url without padding),
    /// or nil when this device could not create one; nil sends no field
    /// at all, so an older engine still pairs the device.
    var proofPublicKey: String?

    enum CodingKeys: String, CodingKey {
        case code
        case deviceName = "device_name"
        case proofPublicKey = "proof_public_key"
    }
}

/// Exchanges a one-time pairing code for a pending device token.
///
/// This is the one unauthenticated call, so it does not go through
/// `MaxClient`, which always sends a device token. The base URL is checked
/// again here: the code only ever goes to an https `*.ts.net` host.
/// `proofPublicKey` is the device-proof key from
/// `DeviceProofKeyStore.publicKeyForPairing()`, or nil when this device
/// has none; maxd stores it only if the owner allows the pairing.
public func exchangePairing(
    baseURL: URL, code: String, name: String, proofPublicKey: String?,
    session: URLSession
) async throws -> PairingExchangeResult {
    guard tailnetBaseURL(baseURL.absoluteString) != nil else {
        throw MaxClientError.invalidURL(path: "v1/pairing/exchange")
    }
    var request = URLRequest(url: baseURL.appendingPathComponent("v1/pairing/exchange"))
    request.httpMethod = "POST"
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    request.setValue("application/json", forHTTPHeaderField: "Accept")
    request.httpBody = try JSONEncoder().encode(
        PairingExchangeRequest(code: code, deviceName: name, proofPublicKey: proofPublicKey)
    )
    let (data, response) = try await session.data(
        for: request, delegate: DeviceEndpointRedirectGuard()
    )
    guard let http = response as? HTTPURLResponse, http.url == request.url else {
        throw MaxClientError.invalidResponse
    }
    guard (200..<300).contains(http.statusCode) else {
        throw MaxClientError.http(
            statusCode: http.statusCode,
            body: String(decoding: data, as: UTF8.self)
        )
    }
    do {
        return try JSONDecoder().decode(PairingExchangeResult.self, from: data)
    } catch {
        throw MaxClientError(decoding: error)
    }
}

/// Whether an error is maxd saying the paired device is still waiting for
/// the Mac owner's decision (403, "waiting for approval on your Mac").
public func isWaitingForApproval(_ error: Error) -> Bool {
    guard let clientError = error as? MaxClientError,
        case .http(let statusCode, let body) = clientError
    else { return false }
    struct Envelope: Decodable { let detail: String }
    guard statusCode == 403,
        let answer = try? JSONDecoder().decode(Envelope.self, from: Data(body.utf8))
    else { return false }
    return answer.detail == "waiting for approval on your Mac"
}
