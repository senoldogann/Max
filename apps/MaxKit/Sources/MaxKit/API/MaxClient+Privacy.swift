import Foundation

private struct ChromeHistoryConsentRequest: Encodable {
    var enabled: Bool
}

private struct EraseRequest: Encodable {
    var confirm: String
    /// Nil sends no proof field: this Mac's local device needs only the
    /// typed word. A paired device always signs.
    var proof: DeviceProof?
}

/// The owner-data routes: `GET /v1/privacy`, `GET /v1/privacy/export` and
/// `POST /v1/privacy/erase` (`docs/privacy.md`). They are listed in
/// `guarded-routes.json`: each method takes the engine's version answer and
/// throws `EngineCapabilityMissing` without a request unless it lists
/// `data_export` (task 526).
extension MaxClient {

    /// What Max keeps on this Mac: the counts the privacy page shows.
    public func privacySummary(engine: VersionOut) async throws -> PrivacySummary {
        try engine.require(.dataExport)
        return try await perform(.get, path: "v1/privacy")
    }

    /// Every chat, the memory files, the schedules and the settings as one
    /// zip archive, straight from the engine.
    public func exportArchive(engine: VersionOut) async throws -> Data {
        try engine.require(.dataExport)
        return try await download(path: "v1/privacy/export")
    }

    /// Erases the owner's data and unpairs every device. The engine answers
    /// 422 unless `confirm` is the typed word, and 403 `needs_device_proof`
    /// when a paired device sends no valid proof.
    public func eraseAllData(
        confirm: String, proof: DeviceProof?, engine: VersionOut
    ) async throws -> EraseReport {
        try engine.require(.dataExport)
        return try await perform(
            .post, path: "v1/privacy/erase", body: EraseRequest(confirm: confirm, proof: proof)
        )
    }

    /// The Chrome history tick and snapshot counts. Guarded by
    /// `chrome_history`, like the other methods here by `data_export`.
    public func chromeHistoryStatus(engine: VersionOut) async throws -> ChromeHistoryStatus {
        try engine.require(.chromeHistory)
        return try await perform(.get, path: "v1/privacy/chrome-history")
    }

    /// Flips the Chrome history tick; the engine answers 403 unless this
    /// is the Mac's local device. Turning it off keeps the snapshot.
    public func setChromeHistoryConsent(
        enabled: Bool, engine: VersionOut
    ) async throws -> ChromeHistoryStatus {
        try engine.require(.chromeHistory)
        return try await perform(
            .put, path: "v1/privacy/chrome-history/consent",
            body: ChromeHistoryConsentRequest(enabled: enabled)
        )
    }

    /// Deletes every imported Chrome history row and turns the tick
    /// off; any active device may, as it may export (task 680).
    public func deleteChromeHistory(engine: VersionOut) async throws -> ChromeHistoryStatus {
        try engine.require(.chromeHistory)
        return try await perform(.delete, path: "v1/privacy/chrome-history")
    }

    /// Imports (or re-imports, replacing the snapshot) the owner's Chrome
    /// history on the Mac; local device only, consent tick required.
    public func importChromeHistory(engine: VersionOut) async throws -> ChromeHistoryImport {
        try engine.require(.chromeHistory)
        return try await perform(.post, path: "v1/privacy/chrome-history/import")
    }
}
