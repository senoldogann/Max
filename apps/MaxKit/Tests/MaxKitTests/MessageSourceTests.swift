import Foundation
import XCTest

@testable import MaxKit

/// Task 698: every send declares where it came from, and the
/// instant-commands switch binds to the engine setting.
final class MessageSourceTests: XCTestCase {

    /// The create body carries each source under its wire name, with
    /// no other keys.
    func testTheCreateBodyPinsEachSource() throws {
        for source in MessageSource.allCases {
            let object = try jsonObject(
                CreateMessageRequest(text: "open Safari", source: source)
            )
            XCTAssertEqual(object.keys.sorted(), ["source", "text"], source.rawValue)
            XCTAssertEqual(object["source"] as? String, source.rawValue)
            XCTAssertEqual(object["text"] as? String, "open Safari")
        }
        XCTAssertEqual(
            MessageSource.allCases.map(\.rawValue),
            ["composer", "dictation", "voice", "intent", "share"]
        )
    }

    /// No source (an engine without `message_source`) leaves the key
    /// out, never null, so the old engine accepts the body.
    func testTheCreateBodyLeavesSourceOutWhenNil() throws {
        let object = try jsonObject(CreateMessageRequest(text: "Hello"))
        XCTAssertEqual(object.keys.sorted(), ["text"])
    }

    /// A journal entry declares its stored source; one written before
    /// sources derives it from the dictated flag.
    func testAPendingEntryDeclaresItsSource() {
        func entry(dictated: Bool, source: MessageSource?) -> PendingChatSend {
            PendingChatSend(
                id: UUID(), conversationID: "chat", text: "hi", date: Date(),
                spokenLanguage: nil, dictated: dictated, source: source
            )
        }
        XCTAssertEqual(entry(dictated: false, source: .intent).declaredSource, .intent)
        XCTAssertEqual(entry(dictated: true, source: nil).declaredSource, .dictation)
        XCTAssertEqual(entry(dictated: false, source: nil).declaredSource, .composer)
    }

    /// The Mac draft reads the switch from the snapshot (absent is
    /// on, the engine default) and sends only a change.
    func testTheDraftBindsTheInstantCommandsSwitch() {
        let off = EngineSettingsSnapshot(values: ["instant_commands": .number(0)])
        XCTAssertFalse(EngineSettingsDraft(snapshot: off).instantCommands)
        XCTAssertTrue(EngineSettingsDraft(snapshot: .init(values: [:])).instantCommands)
        var draft = EngineSettingsDraft(snapshot: off)
        draft.instantCommands = true
        XCTAssertEqual(draft.request(comparedTo: off)?.instantCommands, 1)
        draft.instantCommands = false
        XCTAssertNil(draft.request(comparedTo: off)?.instantCommands)
        // An engine that does not report the switch never gets the
        // field: its settings body refuses unknown keys.
        let unreported = EngineSettingsSnapshot(values: [:])
        XCTAssertNil(draft.request(comparedTo: unreported)?.instantCommands)
    }

    private func jsonObject<T: Encodable>(_ value: T) throws -> [String: Any] {
        let data = try JSONEncoder().encode(value)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }
}
