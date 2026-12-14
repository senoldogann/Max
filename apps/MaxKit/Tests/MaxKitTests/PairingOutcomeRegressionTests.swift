import Foundation
import XCTest
@testable import MaxKit

/// Task 425: unknown HTTP answers must not be interpreted as device removal.
@MainActor
final class PairingOutcomeRegressionTests: XCTestCase {
    private let rejection = #"{"detail":"missing or invalid device token"}"#
    private let waiting = #"{"detail":"waiting for approval on your Mac"}"#

    func testLaunchSeparatesAnEngineTokenRejectionFromAnUnproven401() async throws {
        let authoritative = try await outcome(401, body: rejection, headers: ["WWW-Authenticate": "Bearer"])
        XCTAssertEqual(authoritative, .tokenRejected)
        let missingHeader = try await outcome(401, body: rejection, headers: [:])
        XCTAssertEqual(missingHeader, .httpError(statusCode: 401))
        let differentBody = try await outcome(401, body: #"{"detail":"proxy denied"}"#, headers: ["WWW-Authenticate": "Bearer"])
        XCTAssertEqual(differentBody, .httpError(statusCode: 401))
        let wrongChallenge = try await outcome(401, body: rejection, headers: ["WWW-Authenticate": "Basic"])
        XCTAssertEqual(wrongChallenge, .httpError(statusCode: 401))
    }

    func testLaunchResumesTheEngineReportedPairingWait() async throws {
        let pending = try await outcome(403, body: waiting, headers: [:])
        XCTAssertEqual(pending, .waitingForPairing)
        XCTAssertEqual(resolveConnectionAttempt(outcome: pending), .waitingForPairing)
        let unrelated = try await outcome(403, body: #"{"detail":"not allowed"}"#, headers: [:])
        XCTAssertEqual(unrelated, .httpError(statusCode: 403))
    }

    func testWaitAndUnpairDecisionTables() {
        let approved = VersionOut(apiVersion: 3, engineVersion: "fixture")
        let unproven = MaxClientError.http(statusCode: 401, body: rejection)
        let retryable = [MaxClientError.http(statusCode: 500, body: ""), .http(statusCode: 503, body: "")]
        XCTAssertEqual(pairingWaitDecision(answer: .success(approved)), .approved)
        XCTAssertEqual(pairingWaitDecision(answer: .failure(MaxClientError.deviceTokenRejected)), .refused)
        XCTAssertEqual(pairingWaitDecision(answer: .failure(unproven)), .paused)
        for error in retryable + [.http(statusCode: 403, body: waiting)] {
            XCTAssertEqual(pairingWaitDecision(answer: .failure(error)), .keepWaiting)
        }
        let timeout = URLError(.timedOut)
        XCTAssertEqual(pairingWaitDecision(answer: .failure(timeout)), .keepWaiting)
        XCTAssertEqual(unpairOutcome(for: nil), .forget)
        XCTAssertEqual(unpairOutcome(for: MaxClientError.deviceTokenRejected), .forget)
        for error in retryable + [unproven] {
            XCTAssertEqual(unpairOutcome(for: error), .retry)
        }
        XCTAssertEqual(unpairOutcome(for: timeout), .retry)
        for status in [403, 404, 409] {
            XCTAssertEqual(unpairOutcome(for: MaxClientError.http(statusCode: status, body: "")), .failed)
        }
    }

    func testARejectionFromADifferentResponseURLIsUnproven() throws {
        let requested = try XCTUnwrap(URL(string: "https://first.fixture.ts.net/v1/version"))
        let redirected = try XCTUnwrap(URL(string: "https://second.fixture.ts.net/v1/version"))
        let response = try XCTUnwrap(HTTPURLResponse(
            url: redirected, statusCode: 401, httpVersion: nil,
            headerFields: ["WWW-Authenticate": "Bearer"]
        ))
        XCTAssertEqual(
            MaxClientError.httpError(response: response, body: rejection, requestedURL: requested),
            .http(statusCode: 401, body: rejection)
        )
    }

    private func outcome(
        _ status: Int, body: String, headers: [String: String]
    ) async throws -> ConnectionAttemptOutcome {
        let engine = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: engine.host) }
        let probing = Task {
            do {
                _ = try await engine.client.serverInfo()
                return ConnectionAttemptOutcome.connected
            } catch {
                return connectionAttemptOutcome(for: error)
            }
        }
        let next = await engine.requests.next("GET /v1/version")
        try XCTUnwrap(next).answer(status: status, body: body, headers: headers)
        return await probing.value
    }
}

/// Task 425: no interruption boundary may leave a usable mixed pairing.
final class PairingStoreInterruptionTests: XCTestCase {
    func testSaveInvalidatesOldTokenBeforePublishingAnyNewFields() throws {
        let old = try credentials("a", id: 1)
        let fresh = try credentials("b", id: 2)
        let adapter = InterruptedKeychain(old)
        let store = PairedCredentialsStore(adapter: adapter) { _ in }

        try store.save(fresh)

        XCTAssertEqual(adapter.steps, [.remove(.token), .put(.baseURL), .put(.deviceID), .put(.token)])
        XCTAssertEqual(adapter.observed, [nil, nil, nil, fresh])
        XCTAssertEqual(try store.load(), fresh)
    }

    func testFailedSecondWriteLeavesNoUsablePairing() throws {
        let adapter = InterruptedKeychain(try credentials("a", id: 1))
        adapter.failBeforeWrite = .deviceID
        let store = PairedCredentialsStore(adapter: adapter) { _ in }

        XCTAssertThrowsError(try store.save(credentials("b", id: 2)))
        XCTAssertNil(try store.load())
    }

    func testClearInvalidatesTokenBeforeDeletingOtherFields() throws {
        let adapter = InterruptedKeychain(try credentials("a", id: 1))
        let store = PairedCredentialsStore(adapter: adapter) { _ in }

        try store.clear()

        XCTAssertEqual(adapter.steps, [.remove(.token), .remove(.deviceID), .remove(.baseURL)])
        XCTAssertEqual(adapter.observed, [nil, nil, nil])
        XCTAssertNil(try store.load())
    }

    func testClearOfAnEarlierPairingCannotRemoveTheCurrentTupleOrProof() throws {
        let old = try credentials("a", id: 1)
        let fresh = try credentials("b", id: 2)
        let adapter = InterruptedKeychain(fresh)
        let store = PairedCredentialsStore(adapter: adapter) { _ in }
        var proofRemovals = 0

        XCTAssertFalse(try store.saveIfUnpaired(old))
        XCTAssertFalse(try store.clear(matching: old) { proofRemovals += 1 })
        XCTAssertEqual(try store.load(), fresh)
        XCTAssertTrue(adapter.steps.isEmpty)
        XCTAssertEqual(proofRemovals, 0)
        XCTAssertTrue(try store.clear(matching: fresh) { proofRemovals += 1 })
        XCTAssertEqual(proofRemovals, 1)
        XCTAssertNil(try store.load())
    }

    /// Task 425 review: a locked Keychain must leave the capture usable on
    /// the next Pair again tap, with no credential or proof deletion on failure.
    func testPairAgainCanRetryAKeychainReadForTheSameCapturedTuple() throws {
        let captured = try credentials("a", id: 1)
        let adapter = InterruptedKeychain(captured)
        let store = PairedCredentialsStore(adapter: adapter) { _ in }
        var proofRemovals = 0

        adapter.failRead = true
        XCTAssertThrowsError(try store.clear(matching: captured) { proofRemovals += 1 })
        XCTAssertTrue(adapter.steps.isEmpty)
        XCTAssertEqual(proofRemovals, 0)
        adapter.failRead = false
        XCTAssertTrue(try store.clear(matching: captured) { proofRemovals += 1 })
        XCTAssertEqual(proofRemovals, 1)
        XCTAssertNil(try store.load())
    }

    private func credentials(_ label: String, id: Int) throws -> PairedCredentials {
        PairedCredentials(
            baseURL: try XCTUnwrap(URL(string: "https://\(label).fixture.ts.net")),
            deviceID: id, token: "fixture-\(label)"
        )
    }
}

/// Capture the usable tuple at each fake mutation, as a relaunch would.
private final class InterruptedKeychain: PairedKeychainAdapter, @unchecked Sendable {
    enum Step: Equatable {
        case put(PairedKeychainItem)
        case remove(PairedKeychainItem)
    }

    private var values: [PairedKeychainItem: String]
    private(set) var steps: [Step] = []
    private(set) var observed: [PairedCredentials?] = []
    var failBeforeWrite: PairedKeychainItem?
    var failRead = false

    init(_ initial: PairedCredentials) {
        values = Dictionary(uniqueKeysWithValues: pairedKeychainValues(for: initial).map { ($0.item, $0.value) })
    }

    func read(item: PairedKeychainItem) throws -> String? {
        if failRead { throw PairedKeychainError(operation: .read, item: item, status: -1) }
        return values[item]
    }

    func write(item: PairedKeychainItem, value: String) throws {
        if item == failBeforeWrite {
            throw PairedKeychainError(operation: .write, item: item, status: -1)
        }
        values[item] = value
        observe(.put(item))
    }

    func delete(item: PairedKeychainItem) throws {
        values[item] = nil
        observe(.remove(item))
    }

    private func observe(_ step: Step) {
        steps.append(step)
        observed.append(pairedCredentials(from: values.map { PairedKeychainValue(item: $0.key, value: $0.value) }))
    }
}
