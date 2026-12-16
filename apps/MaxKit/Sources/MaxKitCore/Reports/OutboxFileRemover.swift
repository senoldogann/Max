import Foundation

/// Removing one file from the outbox. The seam exists so a test can
/// make one removal fail and hold the outbox to its order: which file
/// is removed first, and where a delete stops.
package protocol OutboxFileRemover: Sendable {
    /// Removes the file at `url`. A file that is already gone is not a
    /// failure: the only thing asked for is that it does not exist.
    func remove(_ url: URL) throws
}

/// The real remover: the file system's own.
package struct DiskFileRemover: OutboxFileRemover {
    package init() {}

    package func remove(_ url: URL) throws {
        do {
            try FileManager.default.removeItem(at: url)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            return
        }
    }
}
