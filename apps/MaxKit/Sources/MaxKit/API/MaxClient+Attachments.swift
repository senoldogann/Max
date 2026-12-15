import Foundation

/// Reading a stored attachment's bytes: `GET /v1/attachments/{id}`.
///
/// The route predates the guarded-routes list (it is in the baseline
/// tag), so its guard lives in the session, as `message_edit`'s does:
/// the chat calls this only when the engine's version answer lists the
/// `attachments` feature (docs/architecture/guarded-routes.md).
/// Uploading and deleting an attachment belong to the composer task;
/// this is the read a reply's drawn picture needs (task 623).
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
}
