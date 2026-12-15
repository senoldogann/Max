import Foundation

/// One capped download's outcome: the staging file the body landed
/// in (nil when it could not be kept), the answer, and whether the
/// cap stopped it. A transport failure or the caller's own
/// cancellation throws instead, as `session.download(for:)` did.
struct AttachmentDownloadTransfer {
    var file: URL?
    var response: URLResponse?
    var exceededCap: Bool
}

extension MaxClient {

    /// Downloads `request` to `staging` under `cap` bytes, stopping
    /// the transfer the moment the cap is passed (task 646) instead
    /// of landing a whole oversized body and refusing it after. The
    /// caller owns `staging` and the diagnostics; this only moves
    /// bytes. Cancelling the calling task cancels the download.
    func performCappedDownload(
        _ request: URLRequest, cap: Int, staging: URL
    ) async throws -> AttachmentDownloadTransfer {
        let delegate = AttachmentDownloadDelegate(cap: cap, staging: staging)
        let task = session.downloadTask(with: request)
        task.delegate = delegate
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                delegate.attach(continuation)
                task.resume()
            }
        } onCancel: {
            task.cancel()
        }
    }
}

/// The download task's delegate: bytes counted against the cap as
/// they arrive, the finished file moved to staging before the
/// system reclaims it, the waiting continuation resumed exactly
/// once. The lock keeps the gathered state honest across the
/// session's queue and the client actor.
private final class AttachmentDownloadDelegate: NSObject, URLSessionDownloadDelegate,
    @unchecked Sendable
{
    private let staging: URL
    private let lock = NSLock()
    private var cap: ByteCapState
    private var continuation:
        CheckedContinuation<AttachmentDownloadTransfer, Error>?
    private var file: URL?
    private var response: URLResponse?

    init(cap: Int, staging: URL) {
        self.cap = ByteCapState(limit: cap)
        self.staging = staging
    }

    func attach(
        _ continuation: CheckedContinuation<AttachmentDownloadTransfer, Error>
    ) {
        lock.lock()
        self.continuation = continuation
        lock.unlock()
    }

    func urlSession(
        _ session: URLSession, downloadTask: URLSessionDownloadTask,
        didWriteData bytesWritten: Int64, totalBytesWritten: Int64,
        totalBytesExpectedToWrite: Int64
    ) {
        // The expected total is the answer's declared length: past
        // the cap it stops the transfer at the first bytes, and
        // the written total catches an answer that declared less
        // or nothing.
        let observed = max(totalBytesWritten, totalBytesExpectedToWrite)
        lock.lock()
        let exceeded = cap.observe(total: Int(clamping: observed))
        lock.unlock()
        if exceeded {
            downloadTask.cancel()
        }
    }

    func urlSession(
        _ session: URLSession, downloadTask: URLSessionDownloadTask,
        didFinishDownloadingTo location: URL
    ) {
        // The system deletes `location` when this returns; move it
        // to staging now, or record that it could not be kept.
        var kept: URL?
        do {
            try? FileManager.default.removeItem(at: staging)
            try FileManager.default.moveItem(at: location, to: staging)
            kept = staging
        } catch {
            kept = nil
        }
        lock.lock()
        file = kept
        response = downloadTask.response
        lock.unlock()
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask,
        didCompleteWithError error: Error?
    ) {
        lock.lock()
        let continuation = self.continuation
        self.continuation = nil
        let transfer = AttachmentDownloadTransfer(
            file: file, response: response ?? task.response,
            exceededCap: cap.exceeded
        )
        lock.unlock()
        if transfer.exceededCap {
            // Our own cap cancel, not the caller's: the outcome is
            // the refusal, with the answer for the diagnostics.
            continuation?.resume(returning: transfer)
        } else if let error {
            continuation?.resume(throwing: error)
        } else {
            continuation?.resume(returning: transfer)
        }
    }
}
