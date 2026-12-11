import Foundation
import XCTest
@testable import MaxKit

/// The pairing link parser, the waiting-for-approval check and the Keychain
/// item mapping: pure functions, no camera, network or real Keychain.
final class PairingLinkTests: XCTestCase {

    // MARK: - Parser

    func testParsesScannedLink() throws {
        let link = try XCTUnwrap(
            parsePairingLink(
                "max://pair?url=https%3A%2F%2Fmac.tail1234.ts.net%3A8771&code=abc123"
            )
        )
        XCTAssertEqual(link.baseURL.absoluteString, "https://mac.tail1234.ts.net:8771")
        XCTAssertEqual(link.host, "mac.tail1234.ts.net")
        XCTAssertEqual(link.code, "abc123")
    }

    func testParsesPastedLinkWithWhitespace() throws {
        let link = try XCTUnwrap(
            parsePairingLink(
                "  max://pair?code=xyz&url=https%3A%2F%2Fmac.ts.net\n"
            )
        )
        XCTAssertEqual(link.code, "xyz")
        XCTAssertEqual(link.host, "mac.ts.net")
    }

    func testRejectsNonTailnetAndPlainHTTPURLs() {
        for url in [
            "https%3A%2F%2Fexample.com",
            "http%3A%2F%2Fmac.ts.net",
            "https%3A%2F%2Fts.net",
            "https%3A%2F%2Fevilts.net",
            "https%3A%2F%2Fuser%40mac.ts.net",
        ] {
            XCTAssertNil(
                parsePairingLink("max://pair?url=\(url)&code=abc"),
                "accepted \(url)"
            )
        }
    }

    func testRejectsMalformedLinks() {
        for text in [
            "",
            "https://mac.ts.net",
            "max://pair",
            "max://pair?url=https%3A%2F%2Fmac.ts.net",
            "max://pair?code=abc",
            "max://pair?url=https%3A%2F%2Fmac.ts.net&code=",
            "max://other?url=https%3A%2F%2Fmac.ts.net&code=abc",
        ] {
            XCTAssertNil(parsePairingLink(text), "accepted \(text)")
        }
    }

    // MARK: - Waiting for approval

    func testWaitingForApproval() {
        XCTAssertTrue(
            isWaitingForApproval(
                MaxClientError.http(
                    statusCode: 403,
                    body: #"{"detail":"waiting for approval on your Mac"}"#
                )
            )
        )
        XCTAssertFalse(
            isWaitingForApproval(MaxClientError.http(statusCode: 401, body: "revoked"))
        )
        XCTAssertFalse(
            isWaitingForApproval(
                MaxClientError.http(statusCode: 403, body: "forbidden")
            )
        )
        XCTAssertFalse(isWaitingForApproval(MaxClientError.invalidResponse))
    }

    // MARK: - Exchange result decoding

    func testExchangeResultDecoding() throws {
        let data = Data(#"{"device_id":7,"token":"secret","status":"pending"}"#.utf8)
        let result = try JSONDecoder().decode(PairingExchangeResult.self, from: data)
        XCTAssertEqual(result.deviceID, 7)
        XCTAssertEqual(result.token, "secret")
        XCTAssertEqual(result.status, "pending")
    }

    // MARK: - Keychain mapping

    func testKeychainMappingRoundTrip() throws {
        let credentials = PairedCredentials(
            baseURL: try XCTUnwrap(URL(string: "https://mac.tail1234.ts.net:8771")),
            deviceID: 7,
            token: "secret"
        )
        let values = pairedKeychainValues(for: credentials)
        XCTAssertEqual(
            values.map(\.item.account),
            ["paired-base-url", "paired-device-id", "paired-token"]
        )
        XCTAssertEqual(PairedKeychainItem.service, "Max")
        XCTAssertEqual(pairedCredentials(from: values), credentials)
    }

    func testKeychainMappingRejectsIncompleteOrForeignValues() {
        XCTAssertNil(pairedCredentials(from: []))
        XCTAssertNil(
            pairedCredentials(from: [
                PairedKeychainValue(item: .baseURL, value: "https://example.com"),
                PairedKeychainValue(item: .deviceID, value: "7"),
                PairedKeychainValue(item: .token, value: "secret"),
            ])
        )
        XCTAssertNil(
            pairedCredentials(from: [
                PairedKeychainValue(item: .baseURL, value: "https://mac.ts.net"),
                PairedKeychainValue(item: .deviceID, value: "not-a-number"),
                PairedKeychainValue(item: .token, value: "secret"),
            ])
        )
        XCTAssertNil(
            pairedCredentials(from: [
                PairedKeychainValue(item: .baseURL, value: "https://mac.ts.net"),
                PairedKeychainValue(item: .deviceID, value: "7"),
                PairedKeychainValue(item: .token, value: ""),
            ])
        )
    }

    // MARK: - Keychain failures

    func testKeychainFailureThrowsWithStatusAndLogsOnce() {
        let adapter = FailingKeychainAdapter(status: -25308)
        var logged: [PairedKeychainError] = []
        let store = PairedCredentialsStore(adapter: adapter) { logged.append($0) }
        for _ in 0..<2 {
            XCTAssertThrowsError(try store.load()) { error in
                XCTAssertEqual(
                    error as? PairedKeychainError,
                    PairedKeychainError(operation: .read, item: .baseURL, status: -25308)
                )
            }
        }
        XCTAssertEqual(logged.count, 1)
        XCTAssertTrue(logged[0].localizedDescription.contains("-25308"))
    }

    func testKeychainStoreRoundTripsThroughAFakeAdapter() throws {
        let adapter = FakeKeychainAdapter()
        let store = PairedCredentialsStore(adapter: adapter) { _ in
            XCTFail("no failure to log")
        }
        XCTAssertNil(try store.load())
        let credentials = PairedCredentials(
            baseURL: try XCTUnwrap(URL(string: "https://mac.tail1234.ts.net")),
            deviceID: 7,
            token: "secret"
        )
        try store.save(credentials)
        XCTAssertEqual(try store.load(), credentials)
        try store.clear()
        XCTAssertNil(try store.load())
    }
}

/// A Keychain that refuses every read with one OSStatus.
private struct FailingKeychainAdapter: PairedKeychainAdapter {
    var status: Int32

    func read(item: PairedKeychainItem) throws -> String? {
        throw PairedKeychainError(operation: .read, item: item, status: status)
    }

    func write(item: PairedKeychainItem, value: String) throws {
        throw PairedKeychainError(operation: .write, item: item, status: status)
    }

    func delete(item: PairedKeychainItem) throws {
        throw PairedKeychainError(operation: .delete, item: item, status: status)
    }
}

/// An in-memory Keychain.
private final class FakeKeychainAdapter: PairedKeychainAdapter, @unchecked Sendable {
    private var values: [PairedKeychainItem: String] = [:]

    func read(item: PairedKeychainItem) throws -> String? {
        values[item]
    }

    func write(item: PairedKeychainItem, value: String) throws {
        values[item] = value
    }

    func delete(item: PairedKeychainItem) throws {
        values[item] = nil
    }
}
