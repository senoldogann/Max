import Foundation
import LocalAuthentication
import Security
import XCTest
@testable import MaxKit

/// Key error handling and creation races (task 169): the load/signing
/// error table, a locked device never reading as unenrolled, and
/// concurrent pairing creating one key. The store runs over stubbed
/// side effects; no Secure Enclave or Keychain runs here.
final class DeviceProofKeyStoreTests: XCTestCase {

    // MARK: - The error table

    /// One mapping for both branches: only a key that is gone (item not
    /// found, invalidated by a biometric change) deletes the blob.
    /// Context, lockout, locked and transient errors keep it.
    func testKeyErrorOutcomeTable() {
        let cases: [(String, Int, DeviceProofFailure, Bool)] = [
            (NSOSStatusErrorDomain, Int(errSecItemNotFound), .unenrolled, true),
            (NSOSStatusErrorDomain, Int(errSecAuthFailed), .biometricChanged, true),
            (NSOSStatusErrorDomain, Int(errSecInteractionNotAllowed), .deviceLocked, false),
            (NSOSStatusErrorDomain, Int(errSecUserCanceled), .cancelled, false),
            (NSOSStatusErrorDomain, Int(errSecNotAvailable), .notAvailable, false),
            (NSOSStatusErrorDomain, Int(errSecMissingEntitlement), .notAvailable, false),
            (NSOSStatusErrorDomain, Int(errSecParam), .notAvailable, false),
            (LAErrorDomain, LAError.Code.invalidContext.rawValue, .notAvailable, false),
            (LAErrorDomain, LAError.Code.biometryLockout.rawValue, .lockout, false),
            (LAErrorDomain, LAError.Code.biometryNotEnrolled.rawValue, .notEnrolled, false),
            (LAErrorDomain, LAError.Code.userCancel.rawValue, .cancelled, false),
            ("com.example.unknown", -1, .notAvailable, false),
        ]
        for (domain, code, failure, deletesKey) in cases {
            XCTAssertEqual(
                deviceProofKeyErrorOutcome(domain: domain, code: code),
                DeviceProofKeyErrorOutcome(failure: failure, deletesKey: deletesKey),
                "\(domain) \(code)"
            )
        }
    }

    // MARK: - Presence

    func testPresenceDistinguishesLockedFromAbsent() {
        let stub = KeyStoreStub()
        XCTAssertEqual(stub.store.keyPresence(), .absent)
        stub.blob = Data([1])
        XCTAssertEqual(stub.store.keyPresence(), .present)
        stub.readOverride = .locked
        XCTAssertEqual(stub.store.keyPresence(), .locked)
        stub.readOverride = .failed
        XCTAssertEqual(stub.store.keyPresence(), .unavailable)
    }

    // MARK: - Pairing never replaces a key it cannot inspect

    func testLockedDeviceKeepsItsKeyAndCreatesNone() {
        let stub = KeyStoreStub()
        stub.blob = Data([1])
        stub.readOverride = .locked
        XCTAssertNil(stub.store.publicKeyForPairing())
        XCTAssertEqual(stub.makeCount, 0)
        XCTAssertEqual(stub.deleteCount, 0)
        XCTAssertEqual(stub.blob, Data([1]))
    }

    func testTransientLoadErrorKeepsTheKey() {
        let stub = KeyStoreStub()
        stub.blob = Data([1])
        stub.loadFailure = DeviceProofKeyErrorOutcome(
            failure: .notAvailable, deletesKey: false
        )
        XCTAssertNil(stub.store.publicKeyForPairing())
        XCTAssertEqual(stub.makeCount, 0)
        XCTAssertEqual(stub.deleteCount, 0)
        XCTAssertEqual(stub.blob, Data([1]))
    }

    /// A biometric change invalidated the key: the dead blob is deleted
    /// and a fresh key created, the re-pair path.
    func testInvalidatedKeyIsDeletedAndRecreated() {
        let stub = KeyStoreStub()
        stub.blob = Data([9])
        stub.loadFailure = DeviceProofKeyErrorOutcome(
            failure: .biometricChanged, deletesKey: true
        )
        XCTAssertEqual(stub.store.publicKeyForPairing(), "cHVi-1")
        XCTAssertEqual(stub.deleteCount, 1)
        XCTAssertEqual(stub.makeCount, 1)
        XCTAssertEqual(stub.blob, Data([1]))
    }

    func testStoredKeyIsReusedWithoutCreating() {
        let stub = KeyStoreStub()
        stub.blob = Data([3])
        XCTAssertEqual(stub.store.publicKeyForPairing(), "cHVi-3")
        XCTAssertEqual(stub.makeCount, 0)
        XCTAssertEqual(stub.deleteCount, 0)
    }

    // MARK: - Concurrent creation

    /// Two pairing calls racing must not create two keys: the second
    /// waits, then reads the blob the first stored. Creation is slowed
    /// so an unserialized store would overlap and create several.
    func testConcurrentPublicKeyForPairingCreatesOneKey() {
        let stub = KeyStoreStub()
        stub.makeDelay = 0.05
        let results = Results()
        DispatchQueue.concurrentPerform(iterations: 8) { _ in
            results.add(stub.store.publicKeyForPairing())
        }
        XCTAssertEqual(stub.makeCount, 1)
        XCTAssertEqual(results.values.count, 8)
        XCTAssertEqual(Set(results.values.compactMap { $0 }), ["cHVi-1"])
    }
}

/// Collected pairing results from concurrent calls.
private final class Results: @unchecked Sendable {
    private let lock = NSLock()
    private var collected: [String?] = []

    var values: [String?] {
        lock.lock()
        defer { lock.unlock() }
        return collected
    }

    func add(_ value: String?) {
        lock.lock()
        defer { lock.unlock() }
        collected.append(value)
    }
}

/// The key store's side effects as state: one stored blob whose byte
/// names its key (`cHVi-<byte>`), counters, and forced read/load
/// failures. Locked, because concurrent calls drive it.
private final class KeyStoreStub: @unchecked Sendable {
    private let lock = NSLock()
    private var storedBlob: Data?
    private var forcedRead: DeviceProofBlobRead?
    private var forcedLoadFailure: DeviceProofKeyErrorOutcome?
    private var makes = 0
    private var deletes = 0
    var makeDelay: TimeInterval = 0

    var blob: Data? {
        get { withLock { storedBlob } }
        set { withLock { storedBlob = newValue } }
    }

    var readOverride: DeviceProofBlobRead? {
        get { withLock { forcedRead } }
        set { withLock { forcedRead = newValue } }
    }

    var loadFailure: DeviceProofKeyErrorOutcome? {
        get { withLock { forcedLoadFailure } }
        set { withLock { forcedLoadFailure = newValue } }
    }

    var makeCount: Int { withLock { makes } }
    var deleteCount: Int { withLock { deletes } }

    var store: DeviceProofKeyStore {
        DeviceProofKeyStore(
            readBlob: { self.read() },
            writeBlob: { self.write($0) },
            deleteBlob: { self.delete() },
            loadBlob: { self.load($0) },
            makeKey: { self.make() }
        )
    }

    private func withLock<T>(_ body: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return body()
    }

    private func read() -> DeviceProofBlobRead {
        withLock {
            if let forcedRead { return forcedRead }
            guard let storedBlob else { return .absent }
            return .found(storedBlob)
        }
    }

    private func write(_ blob: Data) -> Bool {
        withLock { storedBlob = blob }
        return true
    }

    private func delete() {
        withLock {
            deletes += 1
            storedBlob = nil
        }
    }

    private func load(_ blob: Data) -> DeviceProofBlobLoad {
        if let loadFailure {
            return .failed(loadFailure)
        }
        return .loaded(publicKey: "cHVi-\(blob.first ?? 0)")
    }

    private func make() -> DeviceProofCreatedKey? {
        let number = withLock { () -> Int in
            makes += 1
            return makes
        }
        if makeDelay > 0 {
            Thread.sleep(forTimeInterval: makeDelay)
        }
        return DeviceProofCreatedKey(
            publicKey: "cHVi-\(number)", blob: Data([UInt8(number)])
        )
    }
}
