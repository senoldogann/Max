import Foundation
import XCTest

@testable import MaxKit

/// The quick-ask shortcut store: the standard value on a fresh install, a
/// change that outlives the store, and a stored value that cannot work
/// falling back instead of leaving the owner without a panel.
@MainActor
final class QuickAskShortcutStoreTests: XCTestCase {

    func testAFreshStoreUsesTheStandardShortcut() throws {
        let store = QuickAskShortcutStore(defaults: try makeDefaults())
        XCTAssertEqual(store.shortcut, QuickAskShortcut.standard)
        XCTAssertEqual(store.shortcut.display, "⌥⌘Space")
    }

    func testAChangeOutlivesTheStore() throws {
        let defaults = try makeDefaults()
        let store = QuickAskShortcutStore(defaults: defaults)
        store.shortcut = try QuickAskShortcut(keyCode: 1, modifiers: [.control])

        let reopened = QuickAskShortcutStore(defaults: defaults)
        XCTAssertEqual(reopened.shortcut.keyCode, 1)
        XCTAssertEqual(reopened.shortcut.modifiers, .control)
    }

    func testAResetPutsTheStandardShortcutBack() throws {
        let defaults = try makeDefaults()
        let store = QuickAskShortcutStore(defaults: defaults)
        store.shortcut = try QuickAskShortcut(keyCode: 1, modifiers: [.control])
        store.reset()
        XCTAssertEqual(QuickAskShortcutStore(defaults: defaults).shortcut, QuickAskShortcut.standard)
    }

    func testAStoredValueThatCannotBeAShortcutFallsBackToTheStandard() throws {
        let defaults = try makeDefaults()
        defaults.set(
            Data(#"{"keyCode":49,"modifiers":0}"#.utf8),
            forKey: QuickAskShortcutStore.defaultsKey
        )
        XCTAssertEqual(QuickAskShortcutStore.load(from: defaults), QuickAskShortcut.standard)
    }

    func testGarbageInTheStoreFallsBackToTheStandard() throws {
        let defaults = try makeDefaults()
        defaults.set(Data("not json".utf8), forKey: QuickAskShortcutStore.defaultsKey)
        XCTAssertEqual(QuickAskShortcutStore.load(from: defaults), QuickAskShortcut.standard)
    }

    /// A throwaway defaults suite, removed when the test ends.
    private func makeDefaults() throws -> UserDefaults {
        let suite = "QuickAskShortcutStoreTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite) }
        return defaults
    }
}
