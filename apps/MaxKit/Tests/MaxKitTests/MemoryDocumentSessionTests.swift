import Foundation
import XCTest
@testable import MaxKit

/// A dirty Soul or Memory session is kept through an offline spell and
/// a 409 (task 728, dot's audit of main d7a237a5, item 3): the roots
/// own the sessions and adopt the reconnected client into them, a load
/// or a repeated Edit never wipes the draft, and only the owner's
/// discard-and-reload drops it.
@MainActor
final class MemoryDocumentSessionTests: XCTestCase {

    override func setUp() {
        super.setUp()
        MemoryEngine.reset()
    }

    /// The draft survives the segment reappearing (its load), a second
    /// Edit tap, and the reconnect adopting a new client; the save then
    /// goes to the new client against the original base hash.
    func testADraftSurvivesOfflineAndSavesOnTheReconnectedClient() async {
        let documents = MemoryDocumentsSession(client: makeClient(host: "old.test"))
        await documents.memory.load()
        XCTAssertEqual(documents.memory.document?.content, "old")

        documents.memory.beginEdit()
        documents.memory.draft = "my draft"
        // The segment or viewer reappears after the offline switch and
        // loads again, and Edit is tapped again on the kept session.
        await documents.memory.load()
        documents.memory.beginEdit()
        XCTAssertTrue(documents.memory.editing)
        XCTAssertEqual(documents.memory.draft, "my draft")
        XCTAssertEqual(documents.memory.document?.content, "old")

        documents.adopt(client: makeClient(host: "new.test"))
        await documents.memory.save()

        XCTAssertEqual(MemoryEngine.putHosts, ["new.test"])
        XCTAssertEqual(MemoryEngine.putBaseSHA256, ["sha-old"])
        XCTAssertFalse(documents.memory.editing)
        XCTAssertEqual(documents.memory.document?.content, "my draft")
        XCTAssertNil(documents.memory.issue)
    }

    /// The file changed while the owner was offline: the save on the
    /// reconnected client meets a 409, the draft and the conflict are
    /// kept through loads and Edit taps, and only discarding the draft
    /// reloads the server's version.
    func testADraftSurvivesAConflictUntilTheOwnerDiscardsIt() async {
        let documents = MemoryDocumentsSession(client: makeClient(host: "old.test"))
        await documents.soul.load()
        documents.soul.beginEdit()
        documents.soul.draft = "my draft"

        MemoryEngine.change(file: "soul", content: "changed by a run", sha: "sha-run")
        documents.adopt(client: makeClient(host: "new.test"))
        await documents.soul.save()

        XCTAssertTrue(documents.soul.conflict)
        XCTAssertTrue(documents.soul.editing)
        XCTAssertEqual(documents.soul.draft, "my draft")
        XCTAssertNotNil(documents.soul.issue)

        await documents.soul.load()
        documents.soul.beginEdit()
        XCTAssertTrue(documents.soul.conflict)
        XCTAssertEqual(documents.soul.draft, "my draft")

        await documents.soul.load(discardingDraft: true)
        XCTAssertFalse(documents.soul.conflict)
        XCTAssertFalse(documents.soul.editing)
        XCTAssertEqual(documents.soul.draft, "")
        XCTAssertEqual(documents.soul.document?.content, "changed by a run")
        XCTAssertNil(documents.soul.issue)
    }

    private func makeClient(host: String) -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [MemoryEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://\(host)")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }
}

/// The smallest maxd for the memory documents: each file's content and
/// hash, a PUT that answers 409 when its base hash is not the stored
/// one, and a record of which host each PUT reached.
private final class MemoryEngine: URLProtocol {
    nonisolated(unsafe) private static var documents: [String: (content: String, sha: String)] = [:]
    nonisolated(unsafe) private(set) static var putHosts: [String] = []
    nonisolated(unsafe) private(set) static var putBaseSHA256: [String] = []
    private static let lock = NSLock()

    static func reset() {
        lock.withLock {
            documents = ["soul": ("old", "sha-old"), "memory": ("old", "sha-old")]
            putHosts = []
            putBaseSHA256 = []
        }
    }

    static func change(file: String, content: String, sha: String) {
        lock.withLock { documents[file] = (content, sha) }
    }

    override static func canInit(with request: URLRequest) -> Bool { true }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let file = request.url!.lastPathComponent
        switch request.httpMethod {
        case "PUT":
            let body = Self.readBody(request)
            let fields = (try? JSONSerialization.jsonObject(with: body)) as? [String: String] ?? [:]
            let outcome = Self.lock.withLock { () -> (Int, String) in
                Self.putHosts.append(request.url!.host ?? "")
                Self.putBaseSHA256.append(fields["base_sha256"] ?? "")
                guard let stored = Self.documents[file], fields["base_sha256"] == stored.sha else {
                    return (409, "{}")
                }
                let content = fields["content"] ?? ""
                Self.documents[file] = (content, "sha-saved")
                return (200, Self.documentJSON(file: file, content: content, sha: "sha-saved"))
            }
            respond(outcome.1, status: outcome.0)
        default:
            let stored = Self.lock.withLock { Self.documents[file] ?? ("", "") }
            respond(Self.documentJSON(file: file, content: stored.content, sha: stored.sha))
        }
    }

    override func stopLoading() {}

    private static func documentJSON(file: String, content: String, sha: String) -> String {
        """
        {"file":"\(file)","content":"\(content)","sha256":"\(sha)",\
        "bytes":\(content.utf8.count),"budget_bytes":65536,\
        "updated_at":"2026-12-16T00:00:00Z"}
        """
    }

    private static func readBody(_ request: URLRequest) -> Data {
        if let body = request.httpBody { return body }
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let read = stream.read(&buffer, maxLength: buffer.count)
            if read <= 0 { break }
            data.append(buffer, count: read)
        }
        return data
    }

    private func respond(_ body: String, status: Int = 200) {
        let response = HTTPURLResponse(
            url: request.url!, statusCode: status, httpVersion: nil,
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        if !body.isEmpty {
            client?.urlProtocol(self, didLoad: Data(body.utf8))
        }
        client?.urlProtocolDidFinishLoading(self)
    }
}
