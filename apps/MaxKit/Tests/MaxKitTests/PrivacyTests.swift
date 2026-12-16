import Foundation
import XCTest
@testable import MaxKit

/// The pure parts of the privacy page and its three routes: the typed
/// word, the archive's name, the counts' words, the wire shapes, and the
/// proof a paired device signs over an erase.
final class PrivacyTests: XCTestCase {

    // MARK: - The typed word

    func testTheConfirmationWordTakesAnyCaseAndSurroundingSpace() {
        XCTAssertTrue(privacyConfirmationMatches("erase"))
        XCTAssertTrue(privacyConfirmationMatches("ERASE"))
        XCTAssertTrue(privacyConfirmationMatches("  Erase\n"))
        for other in ["", "erased", "erase max", "sil", "eras"] {
            XCTAssertFalse(privacyConfirmationMatches(other), other)
        }
    }

    // MARK: - A partial erase

    /// Dot's audit of main d7a237a5 (task 753): the erase set the
    /// failed-paths notice and immediately called `onErased`, which on the
    /// phone unpaired and dismissed the sheet, so the only warning that
    /// some paths survived was never seen. A partial erase must warn
    /// first and finish only after the owner acknowledges it.
    func testAPartialEraseWarnsBeforeFinishing() {
        XCTAssertEqual(
            privacyEraseFollowUp(failedPaths: ["chrome-profile", "backups"]),
            .warnThenFinish(failedPaths: ["chrome-profile", "backups"])
        )
    }

    func testACompleteEraseFinishesAtOnce() {
        XCTAssertEqual(privacyEraseFollowUp(failedPaths: []), .finish)
    }

    // MARK: - The archive's name

    func testTheArchiveNameUsesTheEnginesUtcNaming() {
        // 2026-12-13T09:30:05Z.
        let date = Date(timeIntervalSince1970: 1_797_154_205)
        XCTAssertEqual(privacyArchiveFileName(at: date), "max-export-20261213-093005.zip")
    }

    // MARK: - What the archive leaves out

    func testDownloadAndEraseCopyNameEveryArchiveExclusionInBothLanguages() {
        let exclusions = [
            ("attachments", "ekler"),
            ("saved skills", "kayıtlı beceriler"),
            ("drawn pictures", "çizilmiş resimler"),
            ("ideas", "fikirler"),
            ("browser actions", "tarayıcı eylemleri"),
            ("problem reports", "sorun bildirimleri"),
        ]
        for locale in [Locale(identifier: "en_US"), Locale(identifier: "tr")] {
            let isTurkish = locale.identifier.hasPrefix("tr")
            // The archive holds the imported Chrome history (chrome-history.json), so
            // the download sentence must not list it as left out; the erase still
            // deletes it, so the erase sentence names it.
            let chrome = isTurkish ? "Chrome geçmişi" : "Chrome history"
            XCTAssertFalse(
                privacyDownloadSentence(locale: locale).contains(chrome),
                "download \(locale.identifier) lists \(chrome) as left out"
            )
            XCTAssertTrue(
                privacyEraseSentence(locale: locale).contains(chrome),
                "erase \(locale.identifier) omits \(chrome)"
            )
            for (english, turkish) in exclusions {
                let term = isTurkish ? turkish : english
                XCTAssertTrue(
                    privacyDownloadSentence(locale: locale).contains(term),
                    "download \(locale.identifier) omits \(term)"
                )
                XCTAssertTrue(
                    privacyEraseSentence(locale: locale).contains(term),
                    "erase \(locale.identifier) omits \(term)"
                )
            }
        }
    }

    func testPrivacyCopyNoLongerPromisesEverythingAndPointsToChatSaves() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertFalse(
            privacyDownloadSentence(locale: english).lowercased().contains("download everything")
        )
        XCTAssertFalse(privacyDownloadSentence(locale: turkish).contains("her şeyi"))
        XCTAssertTrue(
            privacyDownloadSentence(locale: english).contains(
                "save attachments and drawn pictures from the chat before erasing"
            )
        )
        XCTAssertTrue(
            privacyEraseSentence(locale: english).contains(
                "save any attachments or drawn pictures you want to keep from the chat first"
            )
        )
        XCTAssertTrue(
            privacyDownloadSentence(locale: turkish).contains(
                "sohbetteki ekleri ve çizilmiş resimleri kaydedebilirsin"
            )
        )
        XCTAssertTrue(
            privacyEraseSentence(locale: turkish).contains(
                "sohbetteki ekleri ve çizilmiş resimleri kaydet"
            )
        )
    }

    // MARK: - Byte counts

    func testByteCountsReadAsFileSizes() {
        XCTAssertEqual(privacyBytesText(0), "0 B")
        XCTAssertEqual(privacyBytesText(512), "512 B")
        XCTAssertEqual(privacyBytesText(1024), "1 KB")
        XCTAssertEqual(privacyBytesText(16 * 1024), "16 KB")
        XCTAssertEqual(privacyBytesText(1_468_006), "1.4 MB")
        XCTAssertEqual(privacyBytesText(3 * 1024 * 1024 * 1024), "3 GB")
    }

    // MARK: - The proof a paired device signs

    func testTheEraseProofNamesTheEraseTargetAndPurpose() {
        let bytes = deviceProofCanonicalBytes(
            deviceID: 7, target: .erase, old: "none", new: "none", revision: nil,
            purpose: .erase, nonce: "c29tZS1ub25jZQ"
        )
        XCTAssertEqual(
            String(decoding: bytes, as: UTF8.self),
            "device-proof/v1\n7\nerase\nnone\nnone\nnone\nerase\nc29tZS1ub25jZQ\n"
        )
    }

    // MARK: - Wire shapes

    func testTheSummaryDecodesTheEnginesFieldNames() throws {
        let wire = Data(
            #"{"conversations":3,"messages":40,"goals":1,"schedules":2,"paired_devices":1,"memory_bytes":2048}"#
                .utf8
        )
        let summary = try JSONDecoder().decode(PrivacySummary.self, from: wire)
        XCTAssertEqual(summary.conversations, 3)
        XCTAssertEqual(summary.messages, 40)
        XCTAssertEqual(summary.goals, 1)
        XCTAssertEqual(summary.schedules, 2)
        XCTAssertEqual(summary.pairedDevices, 1)
        XCTAssertEqual(summary.memoryBytes, 2048)
    }

    func testTheEraseReportDecodesTheEnginesFieldNames() throws {
        let wire = Data(
            #"{"erased":true,"removed_rows":12,"removed_paths":6,"unpaired_devices":1,"failed_paths":["chrome-profile"]}"#
                .utf8
        )
        let report = try JSONDecoder().decode(EraseReport.self, from: wire)
        XCTAssertTrue(report.erased)
        XCTAssertEqual(report.removedRows, 12)
        XCTAssertEqual(report.removedPaths, 6)
        XCTAssertEqual(report.unpairedDevices, 1)
        XCTAssertEqual(report.failedPaths, ["chrome-profile"])
    }

    // MARK: - The routes

    func testTheExportRouteHandsBackTheArchivesBytes() async throws {
        PrivacyEngine.reset()
        let client = Self.makeClient(PrivacyEngine.self)
        let archive = try await client.exportArchive(engine: Self.engine)
        XCTAssertEqual(archive, PrivacyEngine.archive)
        XCTAssertEqual(PrivacyEngine.lastMethod, "GET")
        XCTAssertEqual(PrivacyEngine.lastPath, "/v1/privacy/export")
    }

    func testTheEraseRouteSendsTheWordAndTheProof() async throws {
        PrivacyEngine.reset()
        let client = Self.makeClient(PrivacyEngine.self)
        let report = try await client.eraseAllData(
            confirm: "erase",
            proof: DeviceProof(challengeID: "challenge-1", signature: "signature-1"),
            engine: Self.engine
        )
        XCTAssertEqual(report.unpairedDevices, 1)
        XCTAssertEqual(PrivacyEngine.lastMethod, "POST")
        XCTAssertEqual(PrivacyEngine.lastPath, "/v1/privacy/erase")
        let body = try XCTUnwrap(PrivacyEngine.lastBody)
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertEqual(object["confirm"] as? String, "erase")
        let proof = try XCTUnwrap(object["proof"] as? [String: Any])
        XCTAssertEqual(proof["challenge_id"] as? String, "challenge-1")
        XCTAssertEqual(proof["signature"] as? String, "signature-1")
    }

    /// The Mac's local device sends no proof field at all: the engine reads
    /// the absent field as "the typed word is enough here".
    func testTheMacEraseSendsNoProofField() async throws {
        PrivacyEngine.reset()
        let client = Self.makeClient(PrivacyEngine.self)
        _ = try await client.eraseAllData(confirm: "erase", proof: nil, engine: Self.engine)
        let body = try XCTUnwrap(PrivacyEngine.lastBody)
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertNil(object["proof"])
    }

    /// An engine that lists `data_export`, so the guarded routes are sent.
    private static var engine: VersionOut {
        var answer = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        answer.features = [EngineFeature.dataExport.rawValue]
        return answer
    }

    private static func makeClient(_ engine: URLProtocol.Type) -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [engine]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }
}

/// Answers the three privacy routes: counts as JSON, the archive as bytes,
/// and one erase report. Every request's method, path and body are kept.
private final class PrivacyEngine: URLProtocol {
    nonisolated(unsafe) static var archive = Data([0x50, 0x4B, 0x03, 0x04])
    nonisolated(unsafe) static var lastMethod: String?
    nonisolated(unsafe) static var lastPath: String?
    nonisolated(unsafe) static var lastBody: Data?

    static func reset() {
        lastMethod = nil
        lastPath = nil
        lastBody = nil
    }

    override static func canInit(with request: URLRequest) -> Bool {
        true
    }

    override static func canonicalRequest(for request: URLRequest) -> URLRequest {
        request
    }

    override func startLoading() {
        Self.lastMethod = request.httpMethod
        Self.lastPath = request.url?.path
        Self.lastBody = request.httpBody ?? Self.read(request.httpBodyStream)
        let path = Self.lastPath ?? ""
        let (contentType, body): (String, Data) =
            path == "/v1/privacy/export"
            ? ("application/zip", Self.archive)
            : ("application/json", Data(Self.answer(path: path).utf8))
        let response = HTTPURLResponse(
            url: request.url!, statusCode: 200, httpVersion: nil,
            headerFields: ["Content-Type": contentType]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func answer(path: String) -> String {
        if path == "/v1/privacy" {
            return #"{"conversations":1,"messages":2,"goals":0,"schedules":0,"paired_devices":1,"memory_bytes":1024}"#
        }
        return #"{"erased":true,"removed_rows":3,"removed_paths":2,"unpaired_devices":1,"failed_paths":[]}"#
    }

    private static func read(_ stream: InputStream?) -> Data? {
        guard let stream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }
            data.append(buffer, count: count)
        }
        return data
    }

    func testTheChromeHistoryShapesDecodeTheEnginesFieldNames() throws {
        let status = try JSONDecoder().decode(
            ChromeHistoryStatus.self,
            from: Data(
                #"{"consent":true,"imported_count":2,"imported_at":"2026-01-02T03:04:05Z"}"#.utf8
            )
        )
        XCTAssertTrue(status.consent)
        XCTAssertEqual(status.importedCount, 2)
        XCTAssertEqual(status.importedAt, "2026-01-02T03:04:05Z")
        let report = try JSONDecoder().decode(
            ChromeHistoryImport.self,
            from: Data(
                #"{"imported":2,"skipped_non_web":1,"skipped_too_old":0,"skipped_over_cap":0,"earliest_visited_at":null,"latest_visited_at":null,"imported_at":"2026-01-02T03:04:05Z"}"#
                    .utf8
            )
        )
        XCTAssertEqual(report.imported, 2)
        XCTAssertEqual(report.skippedNonWeb, 1)
        XCTAssertNil(report.earliestVisitedAt)
    }

}
