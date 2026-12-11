import Foundation
import XCTest

/// The API version every protected maxd route wants: `X-Max-API: 3`.
/// `GET /v1/version` and the local pairing routes are exempt; `/v1/policy`
/// and `/v1/devices` are not, so both test helpers send it on every call.
/// The engine refuses a protected route with 426 without it.
enum MaxdAPI {
    static let versionHeader = "X-Max-API"
    static let version = "3"
}

/// The local maxd's permission policy over plain HTTP, authenticated with
/// the local device token the runner's data directory holds (the same file
/// `PairingAPI` reads). The permission UI tests use it to prove that a tap
/// on the screen reached the engine, not only the screen's own copy of the
/// answer.
struct PolicyAPI {
    /// The policy as `GET /v1/policy` answers it: the revision and each
    /// category's stored choice, keyed by the engine's category id.
    struct Snapshot {
        let revision: Int
        let choices: [String: String]
    }

    enum Failure: Error {
        case notHTTP
        case unexpectedStatus(Int, String)
        case notReached(String)
    }

    private let baseURL = URL(string: "http://127.0.0.1:8770")!
    private let token: String

    @MainActor
    init() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let tokenURL = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("local-device-token")
        token = try String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// `GET /v1/policy`: the revision and every category's stored choice.
    func policy() async throws -> Snapshot {
        var request = URLRequest(url: baseURL.appendingPathComponent("v1/policy"))
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw Failure.notHTTP
        }
        guard (200..<300).contains(http.statusCode) else {
            throw Failure.unexpectedStatus(
                http.statusCode, String(data: data, encoding: .utf8) ?? ""
            )
        }
        let decoded = try JSONDecoder().decode(Wire.self, from: data)
        return Snapshot(
            revision: decoded.revision,
            choices: Dictionary(
                uniqueKeysWithValues: decoded.categories.map { ($0.id, $0.choice) }
            )
        )
    }

    /// Waits until the engine reports `choice` for `category` at `revision`,
    /// then returns that snapshot. Polls the engine instead of sleeping a
    /// fixed time, so a slow runner only makes the wait longer.
    @MainActor
    static func awaitChoice(
        _ choice: String, for category: String, revision: Int, timeout: TimeInterval
    ) async throws -> Snapshot {
        let api = try PolicyAPI()
        let deadline = Date().addingTimeInterval(timeout)
        var last: Snapshot?
        while Date() < deadline {
            let snapshot = try await api.policy()
            last = snapshot
            if snapshot.choices[category] == choice, snapshot.revision == revision {
                return snapshot
            }
            try await Task.sleep(for: .milliseconds(250))
        }
        let seen = last.map { "revision \($0.revision), \(category) = \($0.choices[category] ?? "missing")" }
        throw Failure.notReached(
            "maxd never reported \(category) = \(choice) at revision \(revision); last: \(seen ?? "no answer")"
        )
    }

    private struct Wire: Decodable {
        struct Category: Decodable {
            let id: String
            let choice: String
        }

        let revision: Int
        let categories: [Category]
    }
}
