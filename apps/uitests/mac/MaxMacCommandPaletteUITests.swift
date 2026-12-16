import Foundation
import XCTest

/// The command palette (`docs/mac-design.md` step 8): `⌘K` opens it on
/// its search field with the recents under it, typing filters through
/// the engine's chat search, `Return` opens the selected chat, and
/// `Esc` closes it again. Task 856: it is the chat list's one route,
/// so its rows rename, pin and delete from the context menu, and a
/// capped list offers "Show all chats" in place.
final class MaxMacCommandPaletteUITests: XCTestCase {
    @MainActor
    func testKeyboardOpenFilterAndReturnOpensChat() async throws {
        continueAfterFailure = false
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let suffix = String(UUID().uuidString.prefix(8))
        let fixture = try PaletteFixture(dataDirectory: dataDirectory)
        let first = try await fixture.createChat(title: "maple \(suffix)")
        let second = try await fixture.createChat(title: "cedar \(suffix)")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(E2EHarness.composer(in: app).waitForExistence(timeout: 20))
        XCTAssertFalse(
            app.buttons["mac-chats-pill"].firstMatch.exists,
            "Chats pill is still in the chat column"
        )

        app.typeKey("k", modifierFlags: .command)
        let search = app.textFields["command-palette-search"].firstMatch
        let row = app.buttons["command-palette-row-\(first)"].firstMatch
        let other = app.buttons["command-palette-row-\(second)"].firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 10))
        // The recents, before anything is typed.
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertTrue(other.waitForExistence(timeout: 10))
        // Typing filters at once: the field takes focus as it opens.
        let focused = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "hasKeyboardFocus == true"), object: search
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [focused], timeout: 5), .completed,
            "the palette search field did not take keyboard focus"
        )
        app.typeText("maple \(suffix)")
        XCTAssertTrue(other.waitForNonExistence(timeout: 10))
        XCTAssertTrue(row.exists)

        // The arrows move the selection without leaving the field; with
        // one match left they wrap back onto it.
        app.typeKey(.downArrow, modifierFlags: [])
        app.typeKey(.upArrow, modifierFlags: [])
        app.typeKey(.return, modifierFlags: [])
        XCTAssertTrue(search.waitForNonExistence(timeout: 10))

        // Return opened exactly that chat, not the other match: the
        // chat column carries the open chat's id (task 856), and the
        // composer is back.
        XCTAssertTrue(
            E2EHarness.element("chat-title-\(first)", in: app)
                .waitForExistence(timeout: 10),
            "Return did not open the chosen chat. Accessibility tree:\n\(app.debugDescription)"
        )
        XCTAssertFalse(E2EHarness.element("chat-title-\(second)", in: app).exists)
        XCTAssertTrue(E2EHarness.composer(in: app).waitForExistence(timeout: 10))
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(search.waitForNonExistence(timeout: 10))

        // Esc closes the palette.
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(search.waitForExistence(timeout: 10))
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(search.waitForNonExistence(timeout: 10))
    }

    /// "Show all chats" lifts the recents cap in place, and a row's
    /// context menu renames the chat (task 856).
    @MainActor
    func testShowAllChatsAndContextMenuRename() async throws {
        continueAfterFailure = false
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let suffix = String(UUID().uuidString.prefix(8))
        let fixture = try PaletteFixture(dataDirectory: dataDirectory)
        var created: [String] = []
        for index in 0..<10 {
            created.append(try await fixture.createChat(title: "overflow \(index) \(suffix)"))
        }
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(E2EHarness.composer(in: app).waitForExistence(timeout: 20))

        app.typeKey("k", modifierFlags: .command)
        let showAll = app.buttons["command-palette-show-all"].firstMatch
        XCTAssertTrue(
            showAll.waitForExistence(timeout: 10),
            "no Show all chats row under the capped recents"
        )
        // The oldest of the ten is past the eight-recents cap.
        let oldest = app.buttons["command-palette-row-\(created[0])"].firstMatch
        XCTAssertFalse(oldest.exists, "the cap did not hide the oldest chat")
        E2EHarness.activate(showAll)
        XCTAssertTrue(oldest.waitForExistence(timeout: 10), "Show all chats revealed nothing")
        XCTAssertTrue(showAll.waitForNonExistence(timeout: 10))

        // The newest row's context menu carries rename and delete;
        // renaming through it retitles the row.
        let newest = app.buttons["command-palette-row-\(created[9])"].firstMatch
        XCTAssertTrue(newest.waitForExistence(timeout: 10))
        newest.rightClick()
        let rename = app.menuItems["command-palette-rename-\(created[9])"].firstMatch
        XCTAssertTrue(rename.waitForExistence(timeout: 10), "no Rename in the row menu")
        XCTAssertTrue(
            app.menuItems["command-palette-delete-\(created[9])"].firstMatch.exists,
            "no Delete chat in the row menu"
        )
        E2EHarness.activate(rename)
        let title = app.textFields["command-palette-rename-title"].firstMatch
        XCTAssertTrue(title.waitForExistence(timeout: 10), "no rename editor")
        E2EHarness.activate(title)
        app.typeKey("a", modifierFlags: .command)
        title.typeText("renamed \(suffix)")
        E2EHarness.activate(app.buttons["command-palette-rename-save"].firstMatch)
        let retitled = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "renamed \(suffix)"),
            object: newest
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [retitled], timeout: 10), .completed,
            "the row did not take the new title"
        )
        app.typeKey(.escape, modifierFlags: [])
    }
}

private struct PaletteFixture {
    struct Chat: Decodable { let id: String }

    private let token: String

    init(dataDirectory: String) throws {
        let url = URL(fileURLWithPath: dataDirectory).appendingPathComponent("local-device-token")
        token = try String(contentsOf: url, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// A titled chat with one seeded message: production listing
    /// excludes chats with no persisted messages (the owner opened
    /// but never sent), so an empty fixture chat would never reach
    /// the palette rows these tests assert on.
    @MainActor
    func createChat(title: String) async throws -> String {
        let data = try await post("v1/conversations", body: ["title": title])
        let id = try JSONDecoder().decode(Chat.self, from: data).id
        _ = try await post(
            "v1/conversations/\(id)/messages",
            body: ["text": "Seeded palette fixture message."]
        )
        return id
    }

    @MainActor
    private func post(_ path: String, body: [String: String]) async throws -> Data {
        var request = URLRequest(url: E2EHarness.engineURL.appendingPathComponent(path))
        request.httpMethod = "POST"
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = try XCTUnwrap(response as? HTTPURLResponse).statusCode
        XCTAssertEqual(status, 201)
        return data
    }
}
