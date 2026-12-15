import Foundation

/// The posted message with its attachments: the engine's
/// `CreateMessageBody`. `message_id` and each of `attachment_ids`
/// are UUIDs on the wire (the engine parses them as UUID4), so they
/// travel in the canonical dashed lowercase form, never the 32 hex
/// digits a stored message id uses. Internal, not private, so the
/// wire test can pin the field names.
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
/// percent-encoded UTF-8, because a header cannot carry arbitrary
/// text. The engine decodes with a strict percent-unescape
/// (`decode_header_name` in the engine's attachments/names.py), so
/// everything outside the RFC 3986 unreserved set is encoded —
/// including non-ASCII letters, which `CharacterSet.alphanumerics`
/// would wrongly let through raw.
func attachmentFilenameHeader(_ filename: String) -> String {
    let unreserved = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    )
    return filename.addingPercentEncoding(withAllowedCharacters: unreserved) ?? ""
}

/// Composer attachments (docs/composer-attachments.md, task 574):
/// upload, read and delete one file, and post a message carrying
/// uploaded files. The composer reaches these only when the
/// engine's version answer lists `attachments`; the loader gates
/// its reads the same way.
extension MaxClient {

    /// Uploads one file under the id the client picked, so a retry
    /// after a lost answer is idempotent: the engine answers 201
    /// for a create, 200 for the same bytes again, 409 for other
    /// bytes under the same id. `progress` reports the fraction of
    /// the body sent, from the upload task's own delegate;
    /// cancelling the calling task cancels the upload. Status and
    /// transport failures throw exactly as `send` throws them, and
    /// the call leaves the same diagnostics event, under the
    /// `v1/attachments/{id}` route template.
    public func uploadAttachment(
        id: UUID,
        conversationID: String,
        filename: String,
        data: Data,
        contentType: String,
        progress: @escaping @Sendable (Double) -> Void
    ) async throws {
        let path = "v1/attachments/\(id.uuidString.lowercased())"
        var request = try authorizedRequest(method: .put, path: path, query: [])
        request.setValue(conversationID, forHTTPHeaderField: "X-Max-Conversation-Id")
        request.setValue(attachmentFilenameHeader(filename), forHTTPHeaderField: "X-Max-Filename")
        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        let requestID = UUID()
        request.setValue(
            requestID.uuidString.lowercased(), forHTTPHeaderField: "X-Max-Request-Id"
        )
        let route = reportRouteTemplate(path: path)
        let started = ContinuousClock.now
        do {
            let (body, response) = try await performUpload(
                request, data: data, progress: progress
            )
            guard let http = response as? HTTPURLResponse else {
                await recordUpload(
                    route: route, status: 0, started: started,
                    errorCode: "invalid_response", requestID: requestID
                )
                throw MaxClientError.invalidResponse
            }
            await recordUpload(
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
            await recordUpload(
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

    /// The most attachment bytes the app accepts in one read; the
    /// engine caps an upload well below this, so a larger answer
    /// is not a stored attachment. Patch B's video will revisit
    /// the number, since a clip may legitimately pass it.
    public static let maxAttachmentBytes = 32 * 1024 * 1024

    /// One attachment's bytes, as the engine stored them. No read
    /// timeout: a file can be tens of megabytes over Tailscale, so
    /// the system's timeout stands, as for a write. The id must be
    /// a UUID before any path is built from it, and the answer is
    /// capped after download, as `cardPicture` caps its picture.
    public func attachmentData(id: String) async throws -> Data {
        let path = "v1/attachments/\(try Self.attachmentPathID(id))"
        var request = try authorizedRequest(method: .get, path: path, query: [])
        request.setValue("*/*", forHTTPHeaderField: "Accept")
        let data = try await send(request, path: path)
        guard data.count <= Self.maxAttachmentBytes else {
            throw MaxClientError.invalidResponse
        }
        return data
    }

    /// Deletes one unclaimed attachment. The engine answers 204,
    /// 404 for an unknown id, and 409 once a message uses it.
    public func deleteAttachment(id: String) async throws {
        try await performVoid(
            .delete, path: "v1/attachments/\(try Self.attachmentPathID(id))"
        )
    }

    /// An attachment id as a path segment: the canonical dashed
    /// lowercase UUID, or `invalidResponse` before a path is built
    /// from anything else a message might carry.
    private static func attachmentPathID(_ id: String) throws -> String {
        guard let uuid = UUID(uuidString: id) else {
            throw MaxClientError.invalidResponse
        }
        return uuid.uuidString.lowercased()
    }

    /// Posts a message carrying already-uploaded attachments. The
    /// text may be empty when the files are the message; the
    /// engine refuses a post with neither. Unlike the queued PUT
    /// this is a plain POST, so the caller's `messageID` is what
    /// makes a retry after a lost answer the same message.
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
    /// through its delegate. The shared session stays the transport
    /// (same pairing, same configuration); the per-task delegate
    /// only observes this upload. Cancelling the Swift task cancels
    /// the upload task, whose completion then throws
    /// `URLError.cancelled`.
    private func performUpload(
        _ request: URLRequest, data: Data,
        progress: @escaping @Sendable (Double) -> Void
    ) async throws -> (Data, URLResponse?) {
        let delegate = AttachmentUploadDelegate(progress: progress)
        let task = session.uploadTask(with: request, from: data)
        task.delegate = delegate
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

    /// One `http` event for an upload, as `send` records for every
    /// other call: route template, status and timing, never a body
    /// or the token.
    private func recordUpload(
        route: String, status: Int, started: ContinuousClock.Instant,
        errorCode: String?, requestID: UUID
    ) async {
        let elapsed = ContinuousClock.now - started
        let milliseconds = Double(elapsed.components.seconds) * 1000
            + Double(elapsed.components.attoseconds) / 1e15
        await diagnostics.record(
            .http(
                at: .now, method: "PUT", route: route, status: status,
                milliseconds: milliseconds, errorCode: errorCode, requestID: requestID
            )
        )
    }

    /// The fixed error code for an upload that never got an HTTP
    /// answer, matching `send`: the `URLError` code number, never
    /// its message, which can carry a URL.
    private static func uploadErrorCode(for error: Error) -> String {
        if let urlError = error as? URLError {
            return "url_\(urlError.code.rawValue)"
        }
        return "transport_failed"
    }
}

/// The upload task's delegate: body progress out, the answer body
/// gathered, and the waiting continuation resumed exactly once when
/// the task completes. Delegate callbacks arrive on the session's
/// serial delegate queue; the lock keeps the gathered state honest
/// regardless, since the continuation is attached from the client
/// actor before the task resumes.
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
