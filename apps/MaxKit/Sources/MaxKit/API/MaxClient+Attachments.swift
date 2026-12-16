import Foundation

/// The posted message with its attachments: the engine's
/// `CreateMessageBody`, UUIDs in canonical dashed lowercase form.
/// Internal, so the wire test can pin the names.
struct CreateMessageWithAttachmentsRequest: Encodable {
    var text: String
    var messageID: String
    var attachmentIDs: [String]

    enum CodingKeys: String, CodingKey {
        case text
        case messageID = "message_id"
        case attachmentIDs = "attachment_ids"
    }
}

/// A file name as the `X-Max-Filename` header carries it:
/// percent-encoded UTF-8 outside the RFC 3986 unreserved set, as the
/// engine strict-unescapes it.
func attachmentFilenameHeader(_ filename: String) -> String {
    let unreserved = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    )
    return filename.addingPercentEncoding(withAllowedCharacters: unreserved) ?? ""
}

/// Composer attachments (docs/composer-attachments.md, task 574),
/// reached only when the engine lists `attachments`.
extension MaxClient {

    /// Uploads one file under the id the client picked, so a retry
    /// after a lost answer is idempotent (201 create, 200 same bytes,
    /// 409 other bytes). `progress` reports the fraction sent;
    /// cancelling the calling task cancels the upload.
    public func uploadAttachment(
        id: UUID,
        conversationID: String,
        filename: String,
        data: Data,
        contentType: String,
        progress: @escaping @Sendable (Double) -> Void
    ) async throws {
        let session = self.session
        try await uploadAttachment(
            id: id, conversationID: conversationID, filename: filename,
            contentType: contentType, progress: progress
        ) { request, delegate in
            let task = session.uploadTask(with: request, from: data)
            task.delegate = delegate
            return task
        }
    }

    /// Uploads one file from disk, streamed from `fileURL` so a video
    /// never loads into memory (task 574 patch B); otherwise as the
    /// data form. The file must stay in place until the call returns.
    public func uploadAttachment(
        id: UUID,
        conversationID: String,
        filename: String,
        fileURL: URL,
        contentType: String,
        progress: @escaping @Sendable (Double) -> Void
    ) async throws {
        let session = self.session
        try await uploadAttachment(
            id: id, conversationID: conversationID, filename: filename,
            contentType: contentType, progress: progress
        ) { request, delegate in
            let task = session.uploadTask(with: request, fromFile: fileURL)
            task.delegate = delegate
            return task
        }
    }

    /// The one upload path both forms share.
    private func uploadAttachment(
        id: UUID,
        conversationID: String,
        filename: String,
        contentType: String,
        progress: @escaping @Sendable (Double) -> Void,
        makeTask: (URLRequest, AttachmentUploadDelegate) -> URLSessionUploadTask
    ) async throws {
        let path = "v1/attachments/\(id.uuidString.lowercased())"
        var request = try authorizedRequest(method: .put, path: path, query: [])
        request.setValue(conversationID, forHTTPHeaderField: "X-Max-Conversation-Id")
        request.setValue(attachmentFilenameHeader(filename), forHTTPHeaderField: "X-Max-Filename")
        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        let requestID = UUID()
        request.setValue(requestID.uuidString.lowercased(), forHTTPHeaderField: "X-Max-Request-Id")
        let route = reportRouteTemplate(path: path)
        let started = ContinuousClock.now
        do {
            let (body, response) = try await performUpload(
                request, progress: progress, makeTask: makeTask
            )
            guard let http = response as? HTTPURLResponse else {
                await recordAttachmentTransfer(
                    method: "PUT",
                    route: route, status: 0, started: started,
                    errorCode: "invalid_response", requestID: requestID
                )
                throw MaxClientError.invalidResponse
            }
            await recordAttachmentTransfer(
                method: "PUT",
                route: route, status: http.statusCode, started: started,
                errorCode: nil, requestID: requestID
            )
            try check(response: http, body: body, requestedURL: request.url)
        } catch let error as URLError where error.code == .cancelled {
            // A cancelled call records nothing, as in `send`: the
            // owner removed the chip, the engine did nothing worth
            // a trail.
            throw error
        } catch let error as MaxClientError {
            throw error
        } catch {
            await recordAttachmentTransfer(
                method: "PUT",
                route: route, status: 0, started: started,
                errorCode: Self.uploadErrorCode(for: error), requestID: requestID
            )
            if let urlError = error as? URLError,
                let failure = tailnetUnreachableFailure(
                    code: urlError.code, host: request.url?.host
                )
            {
                throw failure
            }
            throw error
        }
    }

    /// The most attachment bytes the app accepts in one in-memory
    /// read; a larger answer is not a stored attachment. A video
    /// reads to a file instead, under `maxVideoAttachmentBytes`.
    public static let maxAttachmentBytes = 32 * 1024 * 1024

    /// The most video bytes the app accepts in one download when
    /// the engine's published `video_max_bytes` is not known: the
    /// video ceiling, so a larger answer is not a stored clip.
    public static let maxVideoAttachmentBytes = 200 * 1024 * 1024

    /// One attachment's bytes, as the engine stored them. No read
    /// timeout (a file can be tens of megabytes over Tailscale); the
    /// answer is capped after download, as `cardPicture` caps its.
    /// An id that is not a plain attachment id (letters, digits and
    /// hyphens) is refused before any request, so it can never reach
    /// another route through the path (task 623, kept at the merge).
    /// `fresh` sends the GET with `reloadIgnoringLocalCacheData`:
    /// the library export's recheck must be answered by the
    /// engine, never by URLSession's cache (task 893 review).
    public func attachmentData(id: String, fresh: Bool = false) async throws -> Data {
        guard isSafeAttachmentID(id) else { throw URLError(.badURL) }
        let path = "v1/attachments/\(id)"
        var request = try authorizedRequest(method: .get, path: path, query: [])
        if fresh { request.cachePolicy = .reloadIgnoringLocalCacheData }
        request.setValue("*/*", forHTTPHeaderField: "Accept")
        let data = try await send(request, path: path)
        guard data.count <= Self.maxAttachmentBytes else {
            throw MaxClientError.invalidResponse
        }
        return data
    }

    /// One attachment downloaded to `destination`, as the engine
    /// stored it: the video read, streamed to disk so a clip never
    /// loads into memory (task 574 patch B). The same authorized
    /// request, status handling and diagnostics as `attachmentData`;
    /// cancelling the calling task cancels the download. The
    /// destination's parent must exist; an existing file there is
    /// replaced on success and left alone on failure. `maxBytes` is
    /// the size cap — the published `video_max_bytes` when known,
    /// else `maxVideoAttachmentBytes`. Exactly one diagnostics event
    /// is recorded, whatever fails: a file that cannot be sized, is
    /// over the cap, or cannot be moved into place throws
    /// `invalidResponse`, never a raw Cocoa error after a success.
    public func downloadAttachment(
        id: String, to destination: URL, maxBytes: Int? = nil, fresh: Bool = false
    ) async throws {
        let path = "v1/attachments/\(try Self.attachmentPathID(id))"
        var request = try authorizedRequest(method: .get, path: path, query: [])
        if fresh { request.cachePolicy = .reloadIgnoringLocalCacheData }
        request.setValue("*/*", forHTTPHeaderField: "Accept")
        let requestID = UUID()
        request.setValue(requestID.uuidString.lowercased(), forHTTPHeaderField: "X-Max-Request-Id")
        let route = reportRouteTemplate(path: path)
        let started = ContinuousClock.now
        do {
            // Streamed under the cap, not landed whole and checked
            // after: the transfer stops as soon as the cap passes
            // (task 646), into a staging file beside the destination.
            let staging = destination.deletingLastPathComponent()
                .appendingPathComponent(".max-download-\(UUID().uuidString)")
            let transfer = try await performCappedDownload(
                request, cap: maxBytes ?? Self.maxVideoAttachmentBytes,
                staging: staging
            )
            let downloaded = transfer.file ?? staging
            guard let http = transfer.response as? HTTPURLResponse else {
                try? FileManager.default.removeItem(at: downloaded)
                await recordAttachmentTransfer(
                    method: "GET", route: route, status: 0, started: started,
                    errorCode: "invalid_response", requestID: requestID
                )
                throw MaxClientError.invalidResponse
            }
            guard !transfer.exceededCap else {
                try? FileManager.default.removeItem(at: downloaded)
                await recordAttachmentTransfer(
                    method: "GET", route: route, status: http.statusCode,
                    started: started, errorCode: "invalid_response",
                    requestID: requestID
                )
                throw MaxClientError.invalidResponse
            }
            guard (200..<300).contains(http.statusCode) else {
                let body = Self.downloadErrorBody(downloaded)
                try? FileManager.default.removeItem(at: downloaded)
                await recordAttachmentTransfer(
                    method: "GET", route: route, status: http.statusCode,
                    started: started, errorCode: nil, requestID: requestID
                )
                try check(response: http, body: body, requestedURL: request.url)
                throw MaxClientError.invalidResponse
            }
            do {
                let size = (try? downloaded.resourceValues(forKeys: [.fileSizeKey]))?.fileSize
                guard let size, size <= (maxBytes ?? Self.maxVideoAttachmentBytes) else {
                    throw MaxClientError.invalidResponse
                }
                try? FileManager.default.removeItem(at: destination)
                try FileManager.default.moveItem(at: downloaded, to: destination)
            } catch {
                // The transfer itself answered; what failed is
                // keeping its bytes. One event, in the client's own
                // error words, and no half-kept file either side.
                try? FileManager.default.removeItem(at: downloaded)
                await recordAttachmentTransfer(
                    method: "GET", route: route, status: http.statusCode,
                    started: started, errorCode: "invalid_response",
                    requestID: requestID
                )
                throw MaxClientError.invalidResponse
            }
            await recordAttachmentTransfer(
                method: "GET", route: route, status: http.statusCode,
                started: started, errorCode: nil, requestID: requestID
            )
        } catch let error as URLError where error.code == .cancelled {
            throw error
        } catch let error as MaxClientError {
            throw error
        } catch {
            await recordAttachmentTransfer(
                method: "GET", route: route, status: 0, started: started,
                errorCode: Self.uploadErrorCode(for: error), requestID: requestID
            )
            if let urlError = error as? URLError,
                let failure = tailnetUnreachableFailure(
                    code: urlError.code, host: request.url?.host
                )
            {
                throw failure
            }
            throw error
        }
    }

    /// The first bytes of a failed download, for the error check.
    private static func downloadErrorBody(_ url: URL) -> Data {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return Data() }
        defer { try? handle.close() }
        do {
            return try handle.read(upToCount: 64 * 1024) ?? Data()
        } catch {
            return Data()
        }
    }

    /// Deletes one unclaimed attachment. The engine answers 204,
    /// 404 for an unknown id, and 409 once a message uses it.
    public func deleteAttachment(id: String) async throws {
        try await performVoid(
            .delete, path: "v1/attachments/\(try Self.attachmentPathID(id))"
        )
    }

    /// An attachment id as a path segment: the canonical dashed
    /// lowercase UUID, or `invalidResponse` for anything else.
    private static func attachmentPathID(_ id: String) throws -> String {
        guard let uuid = UUID(uuidString: id) else {
            throw MaxClientError.invalidResponse
        }
        return uuid.uuidString.lowercased()
    }

    /// Posts a message carrying already-uploaded attachments (text
    /// may be empty when the files are the message). A plain POST, so
    /// the caller's `messageID` makes a retry the same message.
    public func sendMessage(
        conversationID: String, text: String, attachmentIDs: [String], messageID: UUID
    ) async throws -> CreatedRun {
        try await perform(
            .post, path: "v1/conversations/\(conversationID)/messages",
            body: CreateMessageWithAttachmentsRequest(
                text: text,
                messageID: messageID.uuidString.lowercased(),
                attachmentIDs: attachmentIDs
            )
        )
    }

    /// Runs one upload task to completion, reporting body progress
    /// through its delegate; the shared session stays the transport.
    /// Cancelling the Swift task cancels the upload task, whose
    /// completion then throws `URLError.cancelled`.
    private func performUpload(
        _ request: URLRequest,
        progress: @escaping @Sendable (Double) -> Void,
        makeTask: (URLRequest, AttachmentUploadDelegate) -> URLSessionUploadTask
    ) async throws -> (Data, URLResponse?) {
        let delegate = AttachmentUploadDelegate(progress: progress)
        let task = makeTask(request, delegate)
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation {
                (continuation: CheckedContinuation<(Data, URLResponse?), Error>) in
                delegate.attach(continuation)
                task.resume()
            }
        } onCancel: {
            task.cancel()
        }
    }

    /// One `http` event for an attachment transfer, as `send`
    /// records: route template, status and timing, never a body.
    private func recordAttachmentTransfer(
        method: String, route: String, status: Int,
        started: ContinuousClock.Instant,
        errorCode: String?, requestID: UUID
    ) async {
        let elapsed = ContinuousClock.now - started
        let milliseconds = Double(elapsed.components.seconds) * 1000
            + Double(elapsed.components.attoseconds) / 1e15
        await diagnostics.record(
            .http(
                at: .now, method: method, route: route, status: status,
                milliseconds: milliseconds, errorCode: errorCode, requestID: requestID
            )
        )
    }

    /// The fixed error code for a transfer with no HTTP answer,
    /// matching `send`: the `URLError` code number, never its message.
    private static func uploadErrorCode(for error: Error) -> String {
        if let urlError = error as? URLError {
            return "url_\(urlError.code.rawValue)"
        }
        return "transport_failed"
    }
}

/// The upload task's delegate: body progress out, the answer body
/// gathered, the waiting continuation resumed exactly once. The lock
/// keeps the gathered state honest across the client actor.
private final class AttachmentUploadDelegate: NSObject, URLSessionTaskDelegate,
    URLSessionDataDelegate, @unchecked Sendable
{
    private let progress: @Sendable (Double) -> Void
    private let lock = NSLock()
    private var continuation: CheckedContinuation<(Data, URLResponse?), Error>?
    private var body = Data()

    init(progress: @escaping @Sendable (Double) -> Void) {
        self.progress = progress
    }

    func attach(_ continuation: CheckedContinuation<(Data, URLResponse?), Error>) {
        lock.lock()
        self.continuation = continuation
        lock.unlock()
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64, totalBytesExpectedToSend: Int64
    ) {
        guard totalBytesExpectedToSend > 0 else { return }
        let fraction = Double(totalBytesSent) / Double(totalBytesExpectedToSend)
        progress(min(max(fraction, 0), 1))
    }

    func urlSession(
        _ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data
    ) {
        lock.lock()
        // The answer is a small JSON receipt or an error detail;
        // cap what is kept so a wrong endpoint cannot spend the
        // device's memory on an upload's answer.
        if body.count < 64 * 1024 {
            body.append(data.prefix(64 * 1024 - body.count))
        }
        lock.unlock()
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?
    ) {
        lock.lock()
        let continuation = self.continuation
        self.continuation = nil
        let body = self.body
        lock.unlock()
        if let error {
            continuation?.resume(throwing: error)
        } else {
            continuation?.resume(returning: (body, task.response))
        }
    }
}
