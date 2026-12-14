import Foundation
import Network
import Synchronization
import XCTest

@testable import MaxKit

/// Task 426 review: device requests must not follow redirects, including
/// the POST carrying the owner's pairing decision.
@MainActor
final class DeviceEndpointRedirectTests: XCTestCase {
    func testTemporaryRedirectDoesNotRepeatThePairingDecision() async throws {
        try await assertNoRedirect(status: 307, path: "/v1/pairing/pending/7/decision") {
            try await $0.decidePairing(id: 7, allow: true)
        }
    }

    func testPermanentRedirectDoesNotRepeatThePairingDecision() async throws {
        try await assertNoRedirect(status: 308, path: "/v1/pairing/pending/7/decision") {
            try await $0.decidePairing(id: 7, allow: true)
        }
    }

    func testAnOrdinaryAuthenticatedRequestDoesNotFollowARedirect() async throws {
        try await assertNoRedirect(status: 307, path: "/v1/conversations") {
            let _: [String] = try await $0.perform(.get, path: "v1/conversations")
        }
    }

    private func assertNoRedirect(
        status: Int, path: String, request: (MaxClient) async throws -> Void
    ) async throws {
        let server = try DeviceRedirectServer(status: status)
        defer { server.listener.cancel() }
        let ready = expectation(description: "Loopback fixture ready")
        server.listener.stateUpdateHandler = { state in
            if case .ready = state { ready.fulfill() }
        }
        server.start()
        let waited = await XCTWaiter.fulfillment(of: [ready], timeout: 10)
        XCTAssertEqual(waited, .completed)
        let port = try XCTUnwrap(server.listener.port?.rawValue)
        let baseURL = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)"))
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 10
        let transport = URLSession(configuration: config)
        defer { transport.invalidateAndCancel() }
        let client = MaxClient(
            baseURL: baseURL, deviceToken: "fixture-token", session: transport,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 20)
        )
        do {
            try await request(client)
            XCTFail("A redirect is not a successful response")
        } catch {
            XCTAssertEqual(error as? MaxClientError, .http(statusCode: status, body: ""))
        }
        XCTAssertEqual(server.paths.withLock { $0 }, [path])
    }
}

/// A real HTTP redirect inside the test process. Keep the listener bound
/// to an OS-assigned port throughout the test; never contact another host.
private final class DeviceRedirectServer: Sendable {
    let listener: NWListener
    let paths = Mutex<[String]>([])
    private let queue = DispatchQueue(label: "MaxKitTests.DeviceRedirectServer")
    private let status: Int

    init(status: Int) throws {
        self.status = status
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        listener = try NWListener(using: parameters)
    }

    func start() {
        listener.newConnectionHandler = { [weak self] connection in
            guard let self else { connection.cancel(); return }
            connection.start(queue: queue)
            receiveRequest(on: connection, buffer: Data())
        }
        listener.start(queue: queue)
    }

    private func receiveRequest(on connection: NWConnection, buffer: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { [weak self] data, _, done, error in
            guard let self, let data, error == nil else { connection.cancel(); return }
            let message = buffer + data
            guard let path = Self.completeHTTPPath(in: message) else {
                if done || message.count > 16_384 { connection.cancel() } else {
                    receiveRequest(on: connection, buffer: message)
                }
                return
            }
            let code = path == "/final" ? "200 OK" : "\(status) Redirect"
            let location = path == "/final" ? "" : "Location: /final\r\n"
            paths.withLock { $0.append(path) }
            let wire = "HTTP/1.1 \(code)\r\n\(location)Content-Length: 0\r\nConnection: close\r\n\r\n"
            connection.send(content: Data(wire.utf8), completion: .contentProcessed { _ in
                connection.cancel()
            })
        }
    }

    private static func completeHTTPPath(in data: Data) -> String? {
        guard let end = data.range(of: Data("\r\n\r\n".utf8)) else { return nil }
        let lines = String(decoding: data[..<end.lowerBound], as: UTF8.self)
            .components(separatedBy: "\r\n")
        let contentLength = lines.dropFirst().first { $0.lowercased().hasPrefix("content-length:") }
            .flatMap { Int($0.dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)) } ?? 0
        guard data.count - end.upperBound >= contentLength else { return nil }
        return lines.first?.split(separator: " ").dropFirst().first.map(String.init)
    }
}
