import Foundation

/// The attachment routes (`PUT`/`GET`/`DELETE /v1/attachments/{id}`)
/// and the message post that claims uploads. They predate the
/// guarded-routes list, so their guard lives in the session: callers
/// reach them only when the version answer lists `attachments`
/// (docs/architecture/guarded-routes.md). The upload and send are
/// what the share-inbox drain (task 444) sends through; the read is
/// what a reply's drawn picture needs (task 623).
extension MaxClient {

    /// The stored bytes of one attachment, with their stored type.
    /// maxd answers 404 for an unknown id, and for a row whose file
    /// is gone. An id that is not a plain attachment id (letters,
    /// digits and hyphens) is refused before any request, so it can
    /// never reach another route through the path.
    public func attachmentData(id: String) async throws -> Data {
        guard isSafeAttachmentID(id) else { throw URLError(.badURL) }
        return try await performData(.get, path: "v1/attachments/\(id)")
    }

    /// Uploads one file for a conversation under a client-picked id:
    /// raw bytes, the conversation in `X-Max-Conversation-Id`, the
    /// name percent-encoded in `X-Max-Filename`
    /// (docs/composer-attachments.md, "Data"). 201 on create, 200 on
    /// a repeat of the same id and body (a retry is idempotent), 409
    /// for the same id with other bytes, 413 over a limit, 422 for a
    /// type Max does not take, 507 full disk, 429 too many uploads.
    public func uploadAttachment(
        id: UUID,
        conversationID: String,
        name: String,
        contentType: String,
        data: Data
    ) async throws {
        var request = try authorizedRequest(
            method: .put, path: "v1/attachments/\(id.uuidString.lowercased())", query: []
        )
        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        request.setValue(conversationID, forHTTPHeaderField: "X-Max-Conversation-Id")
        request.setValue(
            Self.headerEncodedFilename(name), forHTTPHeaderField: "X-Max-Filename"
        )
        request.httpBody = data
        _ = try await send(request, path: "v1/attachments/\(id.uuidString.lowercased())")
    }

    /// Uploads one file from disk, streamed from `fileURL` so a video
    /// never loads into memory; otherwise as the data form. The file
    /// must stay in place until the call returns.
    public func uploadAttachment(
        id: UUID,
        conversationID: String,
        name: String,
        contentType: String,
        fileURL: URL
    ) async throws {
        var request = try authorizedRequest(
            method: .put, path: "v1/attachments/\(id.uuidString.lowercased())", query: []
        )
        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        request.setValue(conversationID, forHTTPHeaderField: "X-Max-Conversation-Id")
        request.setValue(
            Self.headerEncodedFilename(name), forHTTPHeaderField: "X-Max-Filename"
        )
        guard let stream = InputStream(url: fileURL),
            let size = try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize
        else { throw CocoaError(.fileReadUnknown) }
        request.setValue(String(size), forHTTPHeaderField: "Content-Length")
        request.httpBodyStream = stream
        _ = try await send(request, path: "v1/attachments/\(id.uuidString.lowercased())")
    }

    /// Deletes an upload no message claims yet. maxd answers 204, 404
    /// for an unknown id and 409 once a message uses the attachment.
    public func deleteAttachment(id: UUID) async throws {
        try await performVoid(.delete, path: "v1/attachments/\(id.uuidString.lowercased())")
    }

    /// Posts one message carrying uploaded attachments under a
    /// client-picked `messageID`: idempotent on that id, so a retry
    /// never duplicates the message or its run. `text` may be empty
    /// with attachments present. 422 for an unknown, claimed or
    /// other-conversation id; 413 over the per-message total.
    public func sendMessage(
        conversationID: String,
        text: String,
        messageID: UUID,
        attachmentIDs: [UUID]
    ) async throws -> CreatedRun {
        try await perform(
            .post, path: "v1/conversations/\(conversationID)/messages",
            body: CreateAttachmentMessageRequest(
                text: text,
                messageID: messageID.uuidString.lowercased(),
                attachmentIDs: attachmentIDs.map { $0.uuidString.lowercased() }
            )
        )
    }

    /// A file name as `X-Max-Filename` carries it: percent-encoded
    /// UTF-8 with only the unreserved characters left plain, the form
    /// maxd decodes (RFC 8187).
    static func headerEncodedFilename(_ name: String) -> String {
        // ASCII only: `CharacterSet.alphanumerics` would leave a
        // Turkish letter plain, and a header cannot carry it.
        let allowed = CharacterSet(
            charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
        )
        return name.addingPercentEncoding(withAllowedCharacters: allowed) ?? name
    }
}

/// The attachment-carrying message body; ids lowercased, so the
/// wire form is the same on every retry.
private struct CreateAttachmentMessageRequest: Encodable {
    var text: String
    var messageID: String
    var attachmentIDs: [String]

    enum CodingKeys: String, CodingKey {
        case text
        case messageID = "message_id"
        case attachmentIDs = "attachment_ids"
    }
}
