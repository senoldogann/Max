import Foundation
import XCTest

// MARK: - The pairing API, as the phone sees it

/// The local maxd's pairing endpoints over plain HTTP, authenticated with
/// the local device token the runner's data directory holds. The exchange
/// is the phone's call: no token, the code and a device name.
struct PairingAPI {
    struct Code {
        let code: String
        let expiresAt: Date
    }

    struct ListedDevice: Decodable {
        let id: Int
        let name: String
        let kind: String
    }

    struct PendingDevice: Decodable {
        let id: Int
        let name: String
    }

    enum Failure: Error {
        case notHTTP
        case unexpectedStatus(Int, String)
        case badExpiry(String)
        case missingWindow(String)
    }

    let codeSeconds: TimeInterval
    let confirmSeconds: TimeInterval
    private let baseURL = E2EHarness.engineURL
    private let token: String

    @MainActor
    init() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let tokenURL = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("local-device-token")
        token = try String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let environment = ProcessInfo.processInfo.environment
        codeSeconds = try Self.window("MAX_PAIRING_CODE_SECONDS", in: environment)
        confirmSeconds = try Self.window("MAX_PAIRING_CONFIRM_SECONDS", in: environment)
    }

    /// The pairing window the phase gave maxd; run-ui-tests.sh passes the
    /// same value to the runner, so a missing one is a wiring error.
    private static func window(_ name: String, in environment: [String: String]) throws -> TimeInterval {
        guard let raw = environment[name], let seconds = TimeInterval(raw) else {
            throw Failure.missingWindow(name)
        }
        return seconds
    }

    /// Issues a fresh code as the Mac does from the pairing sheet.
    func createCode() async throws -> Code {
        let (data, response) = try await send(
            "v1/pairing", method: "POST", body: nil, authenticated: true, headers: [:]
        )
        try check(response, data: data)
        let decoded = try JSONDecoder().decode(CodeResponse.self, from: data)
        guard let expiresAt = Self.expiryDate(decoded.expiresAt) else {
            throw Failure.badExpiry(decoded.expiresAt)
        }
        return Code(code: decoded.code, expiresAt: expiresAt)
    }

    /// Exchanges `code` for a pending device, as the phone does. Returns
    /// the HTTP status so the expired-code test can assert the refusal.
    func exchange(code: String, deviceName: String) async throws -> Int {
        let body = try JSONSerialization.data(
            withJSONObject: ["code": code, "device_name": deviceName]
        )
        let (_, response) = try await send(
            "v1/pairing/exchange", method: "POST", body: body, authenticated: false,
            headers: ["Tailscale-User-Login": "owner@example.test"]
        )
        return response.statusCode
    }

    /// The devices waiting for the owner's answer.
    func pending() async throws -> [PendingDevice] {
        let (data, response) = try await send(
            "v1/pairing/pending", method: "GET", body: nil, authenticated: true, headers: [:]
        )
        try check(response, data: data)
        return try JSONDecoder().decode([PendingDevice].self, from: data)
    }

    /// Every active device, paired and local alike.
    func devices() async throws -> [ListedDevice] {
        let (data, response) = try await send(
            "v1/devices", method: "GET", body: nil, authenticated: true, headers: [:]
        )
        try check(response, data: data)
        return try JSONDecoder().decode([ListedDevice].self, from: data)
    }

    private struct CodeResponse: Decodable {
        let code: String
        let expiresAt: String
        let url: String?

        enum CodingKeys: String, CodingKey {
            case code
            case expiresAt = "expires_at"
            case url
        }
    }

    private func send(
        _ path: String,
        method: String,
        body: Data?,
        authenticated: Bool,
        headers: [String: String]
    ) async throws -> (Data, HTTPURLResponse) {
        var request = URLRequest(url: baseURL.appendingPathComponent(path))
        request.httpMethod = method
        if authenticated {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            // Protected device routes refuse a request without the API version (426).
            request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        }
        for (field, value) in headers {
            request.setValue(value, forHTTPHeaderField: field)
        }
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw Failure.notHTTP
        }
        return (data, http)
    }

    private func check(_ response: HTTPURLResponse, data: Data) throws {
        guard (200..<300).contains(response.statusCode) else {
            throw Failure.unexpectedStatus(
                response.statusCode, String(data: data, encoding: .utf8) ?? ""
            )
        }
    }

    /// Parses maxd's ISO 8601 expiry, with or without fractional seconds.
    private static func expiryDate(_ raw: String) -> Date? {
        let withFraction = ISO8601DateFormatter()
        withFraction.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = withFraction.date(from: raw) {
            return date
        }
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        return plain.date(from: raw)
    }
}
