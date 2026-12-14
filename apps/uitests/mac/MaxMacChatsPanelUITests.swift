import Foundation
import XCTest

final class MaxMacChatsPanelUITests: XCTestCase {
    @MainActor
    func testSearchRenameAndOpenChat() async throws {
        continueAfterFailure = false
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let suffix = String(UUID().uuidString.prefix(8))
        let original = "maple \(suffix)"
        let renamed = "spruce \(suffix)"
        let fixture = try ChatsPanelFixture(dataDirectory: dataDirectory)
        let first = try await fixture.createChat(title: original)
        let second = try await fixture.createChat(title: "cedar \(suffix)")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        let pill = app.buttons["mac-chats-pill"].firstMatch
        XCTAssertTrue(pill.waitForExistence(timeout: 20))
        E2EHarness.activate(pill)

        let search = app.textFields["chats-panel-search"].firstMatch
        let row = app.buttons["chats-panel-row-\(first)"].firstMatch
        let other = app.buttons["chats-panel-row-\(second)"].firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 10))
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertTrue(other.waitForExistence(timeout: 10))
        replaceText(in: search, with: original, app: app)
        XCTAssertTrue(other.waitForNonExistence(timeout: 10))
        XCTAssertTrue(row.exists)

        row.rightClick()
        let rename = app.menuItems["chats-panel-rename"].firstMatch
        XCTAssertTrue(rename.waitForExistence(timeout: 5))
        E2EHarness.activate(rename)
        let title = app.textFields["chats-panel-rename-title"].firstMatch
        let save = app.buttons["chats-panel-rename-save"].firstMatch
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        replaceText(in: title, with: "", app: app)
        XCTAssertFalse(save.isEnabled, "an empty title must not be submitted")
        replaceText(in: title, with: renamed, app: app)
        XCTAssertTrue(save.isEnabled)
        E2EHarness.activate(save)

        // The engine, not the UI's current row text, supplies search results.
        XCTAssertTrue(row.waitForNonExistence(timeout: 10))
        replaceText(in: search, with: renamed, app: app)
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        E2EHarness.activate(row)
        XCTAssertTrue(search.waitForNonExistence(timeout: 10))

        E2EHarness.activate(pill)
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        assertSelected(row)
    }

    @MainActor
    private func assertSelected(_ row: XCUIElement) {
        let selected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "isSelected == true"), object: row
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [selected], timeout: 10), .completed,
            "opening the row did not make its chat current"
        )
    }

    @MainActor
    private func replaceText(in field: XCUIElement, with value: String, app: XCUIApplication) {
        E2EHarness.activate(field)
        app.typeKey("a", modifierFlags: .command)
        if value.isEmpty {
            app.typeKey(.delete, modifierFlags: [])
        } else {
            field.typeText(value)
        }
    }
}

private struct ChatsPanelFixture {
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
