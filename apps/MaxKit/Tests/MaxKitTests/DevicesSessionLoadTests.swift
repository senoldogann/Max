import Foundation
import XCTest
@testable import MaxKit

/// Loads of Settings → Devices that overlap: every load runs, an answer is
/// shown unless a newer one already is, and a failure only when it is the
/// newest load's.
///
/// Found by the Mac UI test `testPairAndRevokeDevice` on CI run 48966734928
/// (PR #253): the pairing sheet's own reload was still on its way when Done
/// asked for a reload, the second load was dropped because one was in
/// flight, and the phone the owner had just allowed never showed. The first
/// fix kept only the newest load's answer, which a review of PR #253 found
/// loses a good older answer when the newest load is cancelled.
@MainActor
final class DevicesSessionLoadTests: XCTestCase {

    /// The newest load is cancelled (its view went away) while an older one
    /// is in flight: the older answer is shown.
    func testAnOlderAnswerShowsWhenTheNewestLoadIsCancelled() async {
        let session = startSession(devices: [Self.mac])
        let older = await startLoad(session, request: 1)
        let newer = await startLoad(session, request: 2)
        newer.cancel()
        await newer.value
        DevicesEngine.answer(1)
        await older.value

        XCTAssertEqual(session.devices.map(\.name), ["This Mac"])
        XCTAssertTrue(session.hasLoaded)
        XCTAssertFalse(session.isLoading)
    }

    /// A load asked for while another is in flight runs, and the older
    /// answer, arriving last, does not overwrite the newer list.
    func testAnOlderAnswerArrivingLastDoesNotOverwriteANewerOne() async {
        let session = startSession(devices: [Self.mac])
        let older = await startLoad(session, request: 1)
        DevicesEngine.devices = [Self.mac, Self.phone]
        let newer = await startLoad(session, request: 2)
        DevicesEngine.answer(2)
        await newer.value
        DevicesEngine.answer(1)
        await older.value

        XCTAssertEqual(session.devices.map(\.name), ["This Mac", "E2E iPhone"])
        XCTAssertFalse(session.isLoading)
    }

    /// An older load fails after a newer one succeeded: the newer list
    /// stands and no failure is shown.
    func testAnOlderFailureAfterANewerAnswerShowsNoError() async {
        let session = startSession(devices: [Self.mac])
        let older = await startLoad(session, request: 1)
        let newer = await startLoad(session, request: 2)
        DevicesEngine.answer(2)
        await newer.value
        DevicesEngine.fail(1)
        await older.value

        XCTAssertEqual(session.devices.map(\.name), ["This Mac"])
        XCTAssertNil(session.errorText)
    }

    /// The newest load fails, then an older one answers: the older list is
    /// shown, and the failure stays, because the newest attempt did fail.
    func testTheNewestFailureStaysWhenAnOlderAnswerArrivesLater() async {
        let session = startSession(devices: [Self.mac])
        let older = await startLoad(session, request: 1)
        let newer = await startLoad(session, request: 2)
        DevicesEngine.fail(2)
        await newer.value
        DevicesEngine.answer(1)
        await older.value

        XCTAssertEqual(session.devices.map(\.name), ["This Mac"])
        XCTAssertTrue(session.hasLoaded)
        XCTAssertNotNil(session.errorText)
    }

    private static let mac = """
        {"id":1,"name":"This Mac","kind":"local","created_at":"2026-12-09T10:00:00+00:00",\
        "last_seen_at":null,"current":true}
        """
    private static let phone = """
        {"id":3,"name":"E2E iPhone","kind":"paired","created_at":"2026-12-12T11:22:21+00:00",\
        "last_seen_at":null,"current":false}
        """

    private func startSession(devices: [String]) -> DevicesSession {
        DevicesEngine.reset(devices: devices)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [DevicesEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        return DevicesSession(client: client)
    }

    /// Starts a load and waits until its list request, the `request`th,
    /// is held by the engine.
    private func startLoad(_ session: DevicesSession, request: Int) async -> Task<Void, Never> {
        let held = expectation(description: "list request \(request) reached maxd")
        DevicesEngine.onHeld = { count in
            if count == request { held.fulfill() }
        }
        let load = Task { await session.load() }
        await fulfillment(of: [held], timeout: 10)
        return load
    }
}

/// The smallest maxd that lists devices. Every list request is held with
/// the list as it was when it arrived, until the test answers or fails it
/// by its number (1 for the first request).
private final class DevicesEngine: URLProtocol {
    nonisolated(unsafe) static var devices: [String] = []
    nonisolated(unsafe) static var onHeld: ((Int) -> Void)?
    nonisolated(unsafe) private static var held: [(DevicesEngine, String)] = []
    private static let lock = NSLock()

    static func reset(devices: [String]) {
        lock.withLock {
            self.devices = devices
            onHeld = nil
            held = []
        }
    }

    /// Answers the `number`th request with the list it saw when it arrived.
    static func answer(_ number: Int) {
        let (request, body) = lock.withLock { held[number - 1] }
        request.respond(body)
    }

    /// Fails the `number`th request like a dropped connection.
    static func fail(_ number: Int) {
        let request = lock.withLock { held[number - 1].0 }
        request.client?.urlProtocol(request, didFailWithError: URLError(.cannotConnectToHost))
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        let (count, onHeld) = Self.lock.withLock { () -> (Int, ((Int) -> Void)?) in
            Self.held.append((self, "[" + Self.devices.joined(separator: ",") + "]"))
            return (Self.held.count, Self.onHeld)
        }
        onHeld?(count)
    }

    override func stopLoading() {}

    private func respond(_ body: String) {
        let response = HTTPURLResponse(
            url: request.url!, statusCode: 200, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}
