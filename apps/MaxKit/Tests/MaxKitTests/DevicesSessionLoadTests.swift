import Foundation
import XCTest
@testable import MaxKit

/// Loads of Settings → Devices that overlap.
///
/// Found by the Mac UI test `testPairAndRevokeDevice` on CI run 48966734928
/// (PR #253): the pairing sheet's own reload was still on its way when Done
/// asked for a reload, the second load was dropped because one was in
/// flight, and the phone the owner had just allowed never showed.
@MainActor
final class DevicesSessionLoadTests: XCTestCase {

    func testALoadAskedForDuringAnotherKeepsTheNewerList() async {
        DevicesEngine.reset(devices: [Self.mac])
        let session = DevicesSession(client: makeClient())
        let held = expectation(description: "the first list request reached maxd")
        DevicesEngine.onHeld = { held.fulfill() }

        let first = Task { await session.load() }
        await fulfillment(of: [held], timeout: 10)
        DevicesEngine.devices = [Self.mac, Self.phone]
        await session.load()
        DevicesEngine.releaseHeld()
        await first.value

        XCTAssertEqual(session.devices.map(\.name), ["This Mac", "E2E iPhone"])
        XCTAssertFalse(session.isLoading)
    }

    private static let mac = """
        {"id":1,"name":"This Mac","kind":"local","created_at":"2026-12-09T10:00:00+00:00",\
        "last_seen_at":null,"current":true}
        """
    private static let phone = """
        {"id":3,"name":"E2E iPhone","kind":"paired","created_at":"2026-12-12T11:22:21+00:00",\
        "last_seen_at":null,"current":false}
        """

    private func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [DevicesEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }
}

/// The smallest maxd that lists devices. The first list request is held
/// with the list as it was when it arrived, until the test releases it;
/// every later one is answered at once with the current list.
private final class DevicesEngine: URLProtocol {
    nonisolated(unsafe) static var devices: [String] = []
    nonisolated(unsafe) static var onHeld: (() -> Void)?
    nonisolated(unsafe) private static var held: (DevicesEngine, String)?
    nonisolated(unsafe) private static var hasHeld = false
    private static let lock = NSLock()

    static func reset(devices: [String]) {
        lock.withLock {
            self.devices = devices
            onHeld = nil
            held = nil
            hasHeld = false
        }
    }

    /// Answers the held request with the list it saw when it arrived.
    static func releaseHeld() {
        let pending = lock.withLock { () -> (DevicesEngine, String)? in
            defer { held = nil }
            return held
        }
        guard let (request, body) = pending else {
            XCTFail("no list request was held")
            return
        }
        request.answer(body)
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let body = Self.lock.withLock { "[" + Self.devices.joined(separator: ",") + "]" }
        let hold = Self.lock.withLock { () -> (() -> Void)? in
            guard !Self.hasHeld else { return nil }
            Self.hasHeld = true
            Self.held = (self, body)
            return Self.onHeld ?? {}
        }
        if let hold {
            hold()
            return
        }
        answer(body)
    }

    override func stopLoading() {}

    private func answer(_ body: String) {
        let response = HTTPURLResponse(
            url: request.url!, statusCode: 200, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}
