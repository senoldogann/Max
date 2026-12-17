import Foundation
import XCTest
@testable import MaxKit

/// The version handshake: one API version on both sides, and what a mismatch asks for.
final class ApiCompatibilityTests: XCTestCase {

    private func server(_ apiVersion: Int) -> VersionOut {
        VersionOut(apiVersion: apiVersion, engineVersion: "0.1.0")
    }

    func testSameApiVersionIsOk() {
        XCTAssertEqual(
            compatibility(server: server(ClientVersion.current.apiVersion), client: .current),
            .ok
        )
    }

    /// The client 3 table: an API 2 engine asks for a Mac update, API 3
    /// agrees, and an API 4 engine asks for an app update.
    func testClientThreeAgainstServerTwoThreeAndFour() {
        let client = ClientVersion(apiVersion: 3)
        XCTAssertEqual(compatibility(server: server(2), client: client), .updateMac)
        XCTAssertEqual(compatibility(server: server(3), client: client), .ok)
        XCTAssertEqual(compatibility(server: server(4), client: client), .updateApp)
        XCTAssertEqual(updateSide(compatibility(server: server(2), client: client)), .mac)
        XCTAssertNil(updateSide(compatibility(server: server(3), client: client)))
        XCTAssertEqual(updateSide(compatibility(server: server(4), client: client)), .app)
    }

    func testV1AppWithV2EngineAsksForAnAppUpdate() {
        XCTAssertEqual(
            compatibility(server: server(2), client: ClientVersion(apiVersion: 1)),
            .updateApp
        )
    }

    func testTheShippedVersionsMatchTheEngine() {
        // Pinned to API_VERSION in engine/src/maxd/api/auth.py.
        XCTAssertEqual(ClientVersion.current.apiVersion, 3)
        XCTAssertEqual(ClientVersion.apiHeaderField, "X-Max-API")
        XCTAssertEqual(ClientVersion.current.apiHeaderValue, "3")
    }

    /// Task 365: the generated schema carries the API version, so an
    /// apps-only change that bumps one side without the other fails
    /// here even when the engine job does not run.
    func testClientVersionMatchesTheGeneratedSchema() throws {
        let root = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let data = try Data(contentsOf: root.appendingPathComponent("engine/openapi.json"))
        let schema = try XCTUnwrap(
            JSONSerialization.jsonObject(with: data) as? [String: Any]
        )
        let info = try XCTUnwrap(schema["info"] as? [String: Any])
        XCTAssertEqual(info["x-max-api-version"] as? Int, ClientVersion.current.apiVersion)
    }

    func testAnEngineManyVersionsAheadStillAsksForAnAppUpdate() {
        XCTAssertEqual(
            compatibility(server: server(7), client: ClientVersion(apiVersion: 3)),
            .updateApp
        )
    }

    /// Task 390, found by the task 365 design review: a 426 body names
    /// the engine's version, and the side to update follows from it. A
    /// newer engine updates this app, an older engine updates Max on
    /// the Mac, and a body without a readable version falls back to
    /// this app, as the engine's own sentence does.
    func testA426BodyNamesTheSideToUpdate() {
        let client = ClientVersion(apiVersion: 3)
        XCTAssertEqual(
            updateNeededSide(body: body(apiVersion: 4), client: client), .app
        )
        XCTAssertEqual(
            updateNeededSide(body: body(apiVersion: 2), client: client), .mac
        )
        XCTAssertEqual(
            updateNeededSide(body: body(apiVersion: 3), client: client), .app
        )
        XCTAssertEqual(updateNeededSide(body: "", client: client), .app)
        XCTAssertEqual(updateNeededSide(body: "not json", client: client), .app)
        XCTAssertEqual(
            updateNeededSide(body: #"{"detail":"too old"}"#, client: client), .app
        )
    }

    /// Task 500: the live view's refusal is flat (`code`, `error`,
    /// `api_version`, no `detail` wrapper), and it names the side the
    /// same way: an older engine updates Max on the Mac, a newer one
    /// updates this app. Before the fix the flat shape fell back to
    /// this app even for an older engine.
    func testTheLiveViewsFlatRefusalNamesTheSideToUpdate() {
        let client = ClientVersion(apiVersion: 3)
        func flat(_ apiVersion: Int) -> String {
            #"{"code":"api_version_mismatch","error":"too old","api_version":\#(apiVersion)}"#
        }
        XCTAssertEqual(updateNeededSide(body: flat(2), client: client), .mac)
        XCTAssertEqual(updateNeededSide(body: flat(4), client: client), .app)
        XCTAssertEqual(updateNeededSide(body: flat(3), client: client), .app)
    }

    /// Each side's update sentence exists in English and Turkish, and
    /// the two sides never read the same in either language.
    func testEachSidesUpdateMessageExistsInEnglishAndTurkish() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(
            updateNeededMessage(side: .app, locale: english),
            "Update this app to keep using Max. Max on your Mac no longer "
                + "supports this app’s version (\(ClientVersion.current.apiVersion))."
        )
        XCTAssertEqual(
            updateNeededMessage(side: .mac, locale: english),
            "Update Max on your Mac. It doesn’t support this app’s version "
                + "(\(ClientVersion.current.apiVersion)) yet."
        )
        XCTAssertEqual(
            updateNeededMessage(side: .app, locale: turkish),
            "Max’i kullanmaya devam etmek için bu uygulamayı güncelle. "
                + "Mac’teki Max bu uygulamanın sürümünü "
                + "(\(ClientVersion.current.apiVersion)) artık desteklemiyor."
        )
        XCTAssertEqual(
            updateNeededMessage(side: .mac, locale: turkish),
            "Mac’teki Max’i güncelle. Bu uygulamanın sürümünü "
                + "(\(ClientVersion.current.apiVersion)) henüz desteklemiyor."
        )
    }

    /// The engine's 426 detail object, as `require_api_version` writes it.
    private func body(apiVersion: Int) -> String {
        #"{"detail":{"code":"api_version_mismatch","error":"too old","api_version":\#(apiVersion)}}"#
    }

    func testAnEngineDecodesThePublishedVersionFields() throws {
        let current = ClientVersion.current.apiVersion
        let json = Data(#"{"api_version":\#(current),"engine_version":"0.1.0"}"#.utf8)
        let decoded = try JSONDecoder().decode(VersionOut.self, from: json)
        XCTAssertEqual(decoded, server(current))
        XCTAssertEqual(compatibility(server: decoded, client: .current), .ok)
    }

    func testVersionDecodesPushAvailability() throws {
        let off = Data(
            #"{"api_version":3,"engine_version":"0.1.0","push_available":false}"#.utf8
        )
        XCTAssertEqual(
            try JSONDecoder().decode(VersionOut.self, from: off).pushAvailable, false
        )
        let on = Data(
            #"{"api_version":3,"engine_version":"0.1.0","push_available":true}"#.utf8
        )
        XCTAssertEqual(
            try JSONDecoder().decode(VersionOut.self, from: on).pushAvailable, true
        )
        // An older engine never said: the phone keeps asking as before.
        let old = Data(#"{"api_version":3,"engine_version":"0.1.0"}"#.utf8)
        XCTAssertNil(try JSONDecoder().decode(VersionOut.self, from: old).pushAvailable)
    }

    // MARK: - Library metadata (task 871): stable reader and new reader

    /// The library row as the stable app (before task 871) decoded it: only
    /// the fields it knew, strict on each. A new engine's row must still
    /// decode through it, so the added fields may never replace or retype
    /// an old one.
    private struct StableLibraryRow: Decodable {
        let id: String
        let kind: String
        let source: String
        let name: String
        let contentType: String
        let size: Int
        let createdAt: String
        let conversationID: String?
        let messageID: String?

        enum CodingKeys: String, CodingKey {
            case id, kind, source, name, size
            case contentType = "content_type"
            case createdAt = "created_at"
            case conversationID = "conversation_id"
            case messageID = "message_id"
        }
    }

    private static let stableEngineRow = """
        [{"id":"att-1","kind":"media","source":"you","name":"clip.mp4",
          "content_type":"video/mp4","size":2048,
          "created_at":"2026-12-10T07:00:00+00:00",
          "conversation_id":"chat-1","message_id":"msg-1"}]
        """

    private static let newEngineRow = """
        [{"id":"att-1","kind":"media","source":"you","name":"clip.mp4",
          "content_type":"video/mp4","size":2048,
          "created_at":"2026-12-10T07:00:00+00:00",
          "conversation_id":"chat-1","message_id":"msg-1",
          "chat_title":"Trip","width":1920,"height":1080,
          "duration_seconds":12.5}]
        """

    /// The new reader on a row the stable engine wrote: the metadata is
    /// absent, so it decodes as nil and every old field is intact.
    func testNewReaderOpensTheStableEngineLibraryRow() throws {
        let rows = try JSONDecoder().decode(
            [LibraryEntry].self, from: Data(Self.stableEngineRow.utf8)
        )
        let row = try XCTUnwrap(rows.first)
        XCTAssertEqual(row.name, "clip.mp4")
        XCTAssertEqual(row.messageID, "msg-1")
        XCTAssertNil(row.chatTitle)
        XCTAssertNil(row.width)
        XCTAssertNil(row.height)
        XCTAssertNil(row.durationSeconds)
    }

    /// The stable reader on a row the new engine wrote: the extra keys are
    /// ignored and the fields it knew still decode.
    func testStableReaderOpensTheNewEngineLibraryRow() throws {
        let rows = try JSONDecoder().decode(
            [StableLibraryRow].self, from: Data(Self.newEngineRow.utf8)
        )
        let row = try XCTUnwrap(rows.first)
        XCTAssertEqual(row.name, "clip.mp4")
        XCTAssertEqual(row.size, 2048)
        XCTAssertEqual(row.conversationID, "chat-1")
        XCTAssertEqual(row.messageID, "msg-1")
    }

    /// The new reader on the new engine's row reads every added field with
    /// the wire names the engine writes.
    func testNewReaderReadsTheNewEngineLibraryMetadata() throws {
        let rows = try JSONDecoder().decode(
            [LibraryEntry].self, from: Data(Self.newEngineRow.utf8)
        )
        let row = try XCTUnwrap(rows.first)
        XCTAssertEqual(row.chatTitle, "Trip")
        XCTAssertEqual(row.width, 1920)
        XCTAssertEqual(row.height, 1080)
        XCTAssertEqual(row.durationSeconds, 12.5)
    }

    /// The feature name is the one the engine lists (`library_metadata` in
    /// engine/src/maxd/api/routes.py). A stable engine's answer does not
    /// list it, the new one does, and a name this build does not know does
    /// not break the answer.
    func testLibraryMetadataFeatureFollowsTheVersionAnswer() throws {
        let stable = Data(
            #"{"api_version":3,"engine_version":"0.1.0","features":["library"]}"#.utf8
        )
        let stableVersion = try JSONDecoder().decode(VersionOut.self, from: stable)
        XCTAssertTrue(stableVersion.supports(.library))
        XCTAssertFalse(stableVersion.supports(.libraryMetadata))

        let new = Data(
            (#"{"api_version":3,"engine_version":"0.1.0","#
                + #""features":["library","library_metadata","from_the_future"]}"#).utf8
        )
        let newVersion = try JSONDecoder().decode(VersionOut.self, from: new)
        XCTAssertTrue(newVersion.supports(.libraryMetadata))
        XCTAssertEqual(EngineFeature.libraryMetadata.rawValue, "library_metadata")
    }
}
