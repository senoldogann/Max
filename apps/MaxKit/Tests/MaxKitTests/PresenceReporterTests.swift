import Foundation
import XCTest
@testable import MaxKit

/// Task 931, from dot's source review of #1093: a late presence
/// write must not close the new socket or restart the heartbeat.
final class PresenceReporterTests: XCTestCase {
    private let tokenA = #"{"token":"token-a"}"#
    private let foreground = #"{"presence":"foreground"}"#
    func testLateForegroundReportDoesNotRestartHeartbeatAfterBackground() async {
        let (reporter, sockets, client) = makeReporter()
        sockets.configureFirst = { $0.hold("foreground") }
        let firstForeground = Task { await reporter.update(client: client, foreground: true) }
        while sockets.created.isEmpty { await Task.yield() }
        let socket = sockets.created[0]
        await socket.waitUntilHeld()
        await reporter.update(client: client, foreground: false)
        socket.releaseHeldSend()
        await firstForeground.value
        let heartbeat = await reporter.heartbeat
        XCTAssertNil(heartbeat)
        await reporter.update(client: client, foreground: true)
        XCTAssertEqual(sockets.created[1].sent, [tokenA, foreground])
        let restarted = await reporter.heartbeat
        XCTAssertNotNil(restarted)
    }
    func testLateBackgroundReportDoesNotCloseSocketAfterForegroundReturn() async {
        let (reporter, sockets, client) = makeReporter()
        await reporter.update(client: client, foreground: true)
        let socket = sockets.created[0]
        socket.hold("background")
        let toBackground = Task { await reporter.update(client: client, foreground: false) }
        await socket.waitUntilHeld()
        await reporter.update(client: client, foreground: true)
        socket.releaseHeldSend()
        await toBackground.value
        XCTAssertEqual(socket.closeCount, 0)
        let background = #"{"presence":"background"}"#
        XCTAssertEqual(socket.sent, [tokenA, foreground, background, foreground])
        let heartbeat = await reporter.heartbeat
        XCTAssertNotNil(heartbeat)
    }
    func testLateBackgroundReportDoesNotCloseReplacementClientsSocket() async {
        let (reporter, sockets, client) = makeReporter()
        await reporter.update(client: client, foreground: true)
        let oldSocket = sockets.created[0]
        oldSocket.hold("background")
        let toBackground = Task { await reporter.update(client: client, foreground: false) }
        await oldSocket.waitUntilHeld()
        await reporter.update(client: makeClient(token: "token-b"), foreground: true)
        oldSocket.releaseHeldSend()
        await toBackground.value
        XCTAssertEqual(oldSocket.closeCount, 1)
        XCTAssertEqual(sockets.created[1].closeCount, 0)
        XCTAssertEqual(sockets.created[1].sent, [#"{"token":"token-b"}"#, foreground])
    }
    private func makeReporter() -> (PresenceReporter, FakePresenceSockets, MaxClient) {
        let sockets = FakePresenceSockets()
        return (PresenceReporter(makeSocket: { _ in sockets.make() }), sockets, makeClient(token: "token-a"))
    }
    private func makeClient(token: String) -> MaxClient {
        MaxClient(baseURL: URL(string: "http://127.0.0.1:8770")!, deviceToken: token, session: .shared,
                  diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 10))
    }
}

private final class FakePresenceSockets: @unchecked Sendable {
    private let lock = NSLock()
    private var createdStorage: [FakePresenceSocket] = []
    var configureFirst: (@Sendable (FakePresenceSocket) -> Void)?
    var created: [FakePresenceSocket] { lock.withLock { createdStorage } }
    func make() -> FakePresenceSocket {
        lock.withLock {
            let socket = FakePresenceSocket()
            if createdStorage.isEmpty { configureFirst?(socket) }
            createdStorage.append(socket)
            return socket
        }
    }
}

/// A socket whose chosen send can be held until released.
private final class FakePresenceSocket: PresenceSocket, @unchecked Sendable {
    private let lock = NSLock()
    private var sentStorage: [String] = [], holdSubstring: String?
    private var closes = 0, isHeld = false
    private var heldSend: CheckedContinuation<Void, Never>?
    var closeCode: Int { 1000 }
    var sent: [String] { lock.withLock { sentStorage } }
    var closeCount: Int { lock.withLock { closes } }
    func hold(_ substring: String) { lock.withLock { holdSubstring = substring } }
    func send(_ text: String) async throws {
        let shouldHold = lock.withLock { () -> Bool in
            sentStorage.append(text)
            guard let holdSubstring, text.contains(holdSubstring) else { return false }
            self.holdSubstring = nil
            return true
        }
        if shouldHold { await withCheckedContinuation { c in lock.withLock { heldSend = c; isHeld = true } } }
    }
    func waitUntilHeld() async { while !lock.withLock({ isHeld }) { await Task.yield() } }
    func releaseHeldSend() {
        lock.withLock { () -> CheckedContinuation<Void, Never>? in defer { heldSend = nil }; return heldSend }?.resume()
    }
    func receive() async throws { try await Task.sleep(for: .seconds(3600)) }
    func close() { lock.withLock { closes += 1 } }
}
