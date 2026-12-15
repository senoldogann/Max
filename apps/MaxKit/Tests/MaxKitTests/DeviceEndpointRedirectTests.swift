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

    func testEventsStreamDoesNotFollowARedirect() async throws {
        try await assertNoRedirect(
            status: 308, path: "/v1/runs/fixture/events?include_started=true"
        ) { client in
            for try await _ in client.events(runID: "fixture") {
                XCTFail("No event belongs to a redirected stream")
            }
        }
    }

    func testLiveSocketDoesNotOpenTheRedirectedEndpoint() async throws {
        let fixture = try await loopback(status: 307)
        defer { fixture.close() }
        var components = URLComponents(url: fixture.baseURL, resolvingAgainstBaseURL: false)
        components?.scheme = "ws"
        let url = try XCTUnwrap(components?.url)
        let live = LiveClient(session: fixture.session)
        // The first frame would carry this inert token after upgrade.
        // Neither the upgrade nor any frame may go to the second path.
        // A refused upgrade is a dropped socket to the reconnect loop, so
        // the stream reports `.reconnecting` and would retry forever:
        // consuming it to its end never returns. Wait for the first
        // outcome under the hang guard instead, with a first backoff long
        // enough that no second attempt reaches the fixture before the
        // paths are read.
        let outcome = await firstLiveOutcome(
            from: live.connect(
                baseURL: url, token: "fixture-token", stream: .browser, maxWidth: 100,
                maxHeight: 100,
                reconnectPolicy: LiveReconnectPolicy(
                    initialDelay: .seconds(60), maximumDelay: .seconds(60)
                )
            )
        )
        switch outcome {
        case .event(.reconnecting(_)), .failed(_):
            break
        case .event(let event):
            XCTFail("No live frame belongs to a redirected socket, got \(event)")
        case .finished:
            XCTFail("The redirect must fail the connection, not end it cleanly")
        case .timedOut:
            XCTFail(
                "The redirected socket gave no outcome within the hang guard; "
                    + "paths seen: \(fixture.server.paths.withLock { $0 })"
            )
        }
        XCTAssertEqual(fixture.server.paths.withLock { $0 }, ["/v1/live"])
    }

    /// The first thing a live stream does — an event, a failure, a clean
    /// end — or `.timedOut` when none of them happens within the hang
    /// guard, so a stream that never answers fails the test instead of
    /// holding the runner. Ending the race cancels the stream.
    private func firstLiveOutcome(
        from stream: AsyncThrowingStream<LiveStreamEvent, Error>
    ) async -> LiveOutcome {
        await withTaskGroup(of: LiveOutcome.self) { group in
            group.addTask {
                var iterator = stream.makeAsyncIterator()
                do {
                    guard let event = try await iterator.next() else { return .finished }
                    return .event(event)
                } catch {
                    return .failed(String(describing: error))
                }
            }
            group.addTask {
                try? await Task.sleep(for: HeldRequests.hangGuard)
                return .timedOut
            }
            let first = await group.next() ?? .timedOut
            group.cancelAll()
            return first
        }
    }

    func testPairingExchangeDoesNotRepeatTheCodeAtARedirect() async throws {
        let host = "fixture-\(UUID().uuidString.lowercased()).test.ts.net"
        let baseURL = try XCTUnwrap(URL(string: "https://\(host)"))
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [PairingRedirectProtocol.self]
        config.timeoutIntervalForRequest = 10
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        defer { PairingRedirectProtocol.remove(host: host) }
        do {
            _ = try await exchangePairing(
                baseURL: baseURL, code: "fixture-code", name: "Fixture phone",
                proofPublicKey: "fixture-public-key", session: session
            )
            XCTFail("The redirect is not a pairing receipt")
        } catch {
            XCTAssertEqual(error as? MaxClientError, .http(statusCode: 307, body: ""))
        }
        XCTAssertEqual(PairingRedirectProtocol.paths(host: host), ["/v1/pairing/exchange"])
    }

    private func assertNoRedirect(
        status: Int, path: String, request: (MaxClient) async throws -> Void
    ) async throws {
        let fixture = try await loopback(status: status)
        defer { fixture.close() }
        let client = MaxClient(
            baseURL: fixture.baseURL, deviceToken: "fixture-token", session: fixture.session,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 20)
        )
        do {
            try await request(client)
            XCTFail("A redirect is not a successful response")
        } catch {
            XCTAssertEqual(error as? MaxClientError, .http(statusCode: status, body: ""))
        }
        XCTAssertEqual(fixture.server.paths.withLock { $0 }, [path])
    }

    private func loopback(status: Int) async throws -> LoopbackRedirectFixture {
        let server = try DeviceRedirectServer(status: status)
        do {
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
            return LoopbackRedirectFixture(
                baseURL: baseURL, server: server, session: URLSession(configuration: config)
            )
        } catch {
            server.listener.cancel()
            throw error
        }
    }
}

/// How a live stream first answered, as `firstLiveOutcome` reports it.
private enum LiveOutcome: Sendable {
    case event(LiveStreamEvent)
    case failed(String)
    case finished
    case timedOut
}

private struct LoopbackRedirectFixture {
    let baseURL: URL
    let server: DeviceRedirectServer
    let session: URLSession

    func close() {
        session.invalidateAndCancel()
        server.listener.cancel()
    }
}

/// The public exchange validates a tailnet HTTPS URL. Intercept both
/// endpoints in this URLSession so the test never contacts a tailnet.
private final class PairingRedirectProtocol: URLProtocol {
    private static let requests = Mutex<[String: [String]]>([:])

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    static func paths(host: String) -> [String] {
        requests.withLock { $0[host, default: []] }
    }

    static func remove(host: String) {
        requests.withLock { $0[host] = nil }
    }

    override func startLoading() {
        guard let url = request.url, let host = url.host() else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        Self.requests.withLock { $0[host, default: []].append(url.path()) }
        if url.path() == "/v1/pairing/exchange",
            let target = URL(string: "/final", relativeTo: url)?.absoluteURL,
            let redirect = HTTPURLResponse(
                url: url, statusCode: 307, httpVersion: "HTTP/1.1",
                headerFields: ["Location": target.absoluteString, "Content-Length": "0"]
            )
        {
            var next = request
            next.url = target
            client?.urlProtocol(self, wasRedirectedTo: next, redirectResponse: redirect)
            // A refused redirect ends this load with the 3xx itself; a
            // followed one starts a new load and ignores these two calls.
            client?.urlProtocol(self, didReceive: redirect, cacheStoragePolicy: .notAllowed)
            client?.urlProtocolDidFinishLoading(self)
        } else if let response = HTTPURLResponse(
            url: url, statusCode: 418, httpVersion: "HTTP/1.1", headerFields: nil
        ) {
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocolDidFinishLoading(self)
        }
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
            let code = path == "/final" ? "418 Fixture" : "\(status) Redirect"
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
