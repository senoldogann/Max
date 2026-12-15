import Foundation
import XCTest

/// The command palette (`docs/mac-design.md` step 8): `⌘K` opens it on
/// its search field with the recents under it, typing filters through
/// the engine's chat search, `Return` opens the selected chat, and
/// `Esc` closes it again.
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
        let pill = app.buttons["mac-chats-pill"].firstMatch
        XCTAssertTrue(pill.waitForExistence(timeout: 20))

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

        // Return opened that chat: the chat list panel marks it current.
        E2EHarness.activate(pill)
        let panelRow = app.buttons["chats-panel-row-\(first)"].firstMatch
        XCTAssertTrue(panelRow.waitForExistence(timeout: 10))
        let selected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isSelected == true"), object: panelRow
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [selected], timeout: 10), .completed,
            "Return in the palette did not open the selected chat"
        )
        E2EHarness.activate(pill)
        XCTAssertTrue(panelRow.waitForNonExistence(timeout: 10))

        // Esc closes the palette.
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(search.waitForExistence(timeout: 10))
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(search.waitForNonExistence(timeout: 10))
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

    @MainActor
    func createChat(title: String) async throws -> String {
        let url = E2EHarness.engineURL.appendingPathComponent("v1/conversations")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(["title": title])
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = try XCTUnwrap(response as? HTTPURLResponse).statusCode
        XCTAssertEqual(status, 201)
        return try JSONDecoder().decode(Chat.self, from: data).id
    }
}
