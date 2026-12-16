import Foundation
import Synchronization
import XCTest
@testable import MaxKit

/// The attachment upload, delete and attachment-carrying send the
/// share-inbox drain uses (task 444).
final class AttachmentUploadTests: XCTestCase {

    func testUploadSendsRawBytesAndHeadersThenDelete() async throws {
        let (client, host) = UploadEngine.makeClient()
        defer { UploadEngine.release(host: host) }
        let id = UUID(uuidString: "123e4567-e89b-42d3-a456-426614174000")!

        try await client.uploadAttachment(
            id: id, conversationID: "c-1", filename: "kış fotoğrafı.heic",
            data: Data("jpeg".utf8), contentType: "image/jpeg", progress: { _ in }
        )
        try await client.deleteAttachment(id: id.uuidString.lowercased())

        let requests = UploadEngine.requests(host: host)
        XCTAssertEqual(requests.map(\.line), [
            "PUT /v1/attachments/123e4567-e89b-42d3-a456-426614174000",
            "DELETE /v1/attachments/123e4567-e89b-42d3-a456-426614174000",
        ])
        XCTAssertEqual(requests.first?.contentType, "image/jpeg")
        XCTAssertEqual(requests.first?.conversationID, "c-1")
        // Percent-encoded UTF-8, the form maxd decodes.
        XCTAssertEqual(requests.first?.filename, "k%C4%B1%C5%9F%20foto%C4%9Fraf%C4%B1.heic")
        XCTAssertEqual(requests.first?.body, Data("jpeg".utf8))
    }

    func testUploadRefusalSurfacesTheStatus() async {
        let (client, host) = UploadEngine.makeClient(status: 413)
        defer { UploadEngine.release(host: host) }
        do {
            try await client.uploadAttachment(
                id: UUID(), conversationID: "c-1", filename: "a.pdf",
                data: Data(), contentType: "application/pdf", progress: { _ in }
            )
            XCTFail("a 413 must throw")
        } catch let error as MaxClientError {
            guard case .http(let status, _) = error else {
                return XCTFail("expected http, got \(error)")
            }
            XCTAssertEqual(status, 413)
        } catch {
            XCTFail("expected MaxClientError, got \(error)")
        }
    }

    func testSendWithAttachmentsCarriesBothIds() async throws {
        let (client, host) = UploadEngine.makeClient()
        defer { UploadEngine.release(host: host) }
        let messageID = UUID(uuidString: "123e4567-e89b-42d3-a456-426614174001")!
        let attachmentID = UUID(uuidString: "123e4567-e89b-42d3-a456-426614174002")!

        let run = try await client.sendMessage(
            conversationID: "c-1", text: "",
            attachmentIDs: [attachmentID.uuidString.lowercased()], messageID: messageID
        )

        XCTAssertEqual(run.runID, "run-1")
        let request = UploadEngine.requests(host: host).first
        XCTAssertEqual(request?.line, "POST /v1/conversations/c-1/messages")
        let body = try XCTUnwrap(request?.body)
        let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
        XCTAssertEqual(fields["text"] as? String, "")
        XCTAssertEqual(fields["message_id"] as? String, messageID.uuidString.lowercased())
        XCTAssertEqual(fields["attachment_ids"] as? [String], [attachmentID.uuidString.lowercased()])
    }
}

/// An engine that records each request whole and answers one status,
/// one host per client.
final class UploadEngine: URLProtocol {
    struct Recorded: Sendable {
        var line: String
        var contentType: String?
        var conversationID: String?
        var filename: String?
        var body: Data?
    }

    private static let records = Mutex<[String: [Recorded]]>([:])
    private static let statuses = Mutex<[String: Int]>([:])

    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let host = request.url?.host() ?? ""
        let recorded = Recorded(
            line: "\(request.httpMethod ?? "GET") \(request.url?.path ?? "")",
            contentType: request.value(forHTTPHeaderField: "Content-Type"),
            conversationID: request.value(forHTTPHeaderField: "X-Max-Conversation-Id"),
            filename: request.value(forHTTPHeaderField: "X-Max-Filename"),
            body: HeldEngine.body(of: request)
        )
        Self.records.withLock { $0[host, default: []].append(recorded) }
        let status = Self.statuses.withLock { $0[host] ?? 201 }
        guard let url = request.url,
            let response = HTTPURLResponse(
                url: url, statusCode: status, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )
        else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(#"{"run_id":"run-1"}"#.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    static func makeClient(status: Int = 201) -> (client: MaxClient, host: String) {
        let host = "upload-\(UUID().uuidString.lowercased()).test"
        records.withLock { $0[host] = [] }
        statuses.withLock { $0[host] = status }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [UploadEngine.self]
        let client = MaxClient(
            baseURL: URL(string: "http://\(host)")!, deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        return (client, host)
    }

    static func requests(host: String) -> [Recorded] { records.withLock { $0[host] ?? [] } }

    static func release(host: String) {
        records.withLock { $0[host] = nil }
        statuses.withLock { $0[host] = nil }
    }
}
