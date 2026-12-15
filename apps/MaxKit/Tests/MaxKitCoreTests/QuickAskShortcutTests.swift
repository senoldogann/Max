import Foundation
import XCTest

@testable import MaxKitCore

/// The quick-ask shortcut value: what the owner reads, what the recorder may
/// accept, and the stored form that decoding must refuse when it could not
/// work.
final class QuickAskShortcutTests: XCTestCase {

    func testTheStandardShortcutIsOptionCommandSpace() {
        XCTAssertEqual(QuickAskShortcut.standard.display, "⌥⌘Space")
        XCTAssertEqual(QuickAskShortcut.standard.keyCode, QuickAskKeyName.spaceKeyCode)
        XCTAssertEqual(QuickAskShortcut.standard.modifiers, [.option, .command])
    }

    /// Apple writes the modifiers in one order, wherever they came from.
    func testModifiersReadInAppleOrder() throws {
        let shortcut = try QuickAskShortcut(
            keyCode: 0, modifiers: [.command, .shift, .control, .option]
        )
        XCTAssertEqual(shortcut.display, "⌃⌥⇧⌘A")
    }

    /// Shift with another modifier is a shortcut; the order still holds.
    func testShiftWithAnotherModifierIsAllowed() throws {
        let shortcut = try QuickAskShortcut(keyCode: QuickAskKeyName.spaceKeyCode, modifiers: [.option, .shift])
        XCTAssertEqual(shortcut.display, "⌥⇧Space")
    }

    func testControlAloneIsAShortcut() throws {
        let shortcut = try QuickAskShortcut(keyCode: 1, modifiers: [.control])
        XCTAssertEqual(shortcut.display, "⌃S")
    }

    func testAShortcutNeedsAModifier() {
        XCTAssertThrowsError(try QuickAskShortcut(keyCode: 49, modifiers: [])) { error in
            XCTAssertEqual(error as? QuickAskShortcutError, .missingModifier)
        }
    }

    /// Shift alone is typing, so the panel would open while the owner works.
    func testShiftAloneIsRefused() {
        XCTAssertThrowsError(try QuickAskShortcut(keyCode: 49, modifiers: [.shift])) { error in
            XCTAssertEqual(error as? QuickAskShortcutError, .shiftOnly)
        }
    }

    func testAKeyWithoutANameIsRefused() {
        XCTAssertThrowsError(try QuickAskShortcut(keyCode: 0xFFFF, modifiers: [.command])) { error in
            XCTAssertEqual(error as? QuickAskShortcutError, .unsupportedKey)
        }
    }

    func testUnknownModifierBitsAreDropped() throws {
        let shortcut = try QuickAskShortcut(
            keyCode: 49, modifiers: [.command, QuickAskShortcut.Modifiers(rawValue: 1 << 9)]
        )
        XCTAssertEqual(shortcut.modifiers, .command)
    }

    func testAStoredShortcutSurvivesACodingRoundTrip() throws {
        let shortcut = try QuickAskShortcut(keyCode: 1, modifiers: [.control, .shift])
        let data = try JSONEncoder().encode(shortcut)
        XCTAssertEqual(try JSONDecoder().decode(QuickAskShortcut.self, from: data), shortcut)
    }

    /// A stored value with no modifier must not decode into a live shortcut.
    func testDecodingRefusesAStoredShortcutWithNoModifier() {
        let data = Data(#"{"keyCode":49,"modifiers":0}"#.utf8)
        XCTAssertThrowsError(try JSONDecoder().decode(QuickAskShortcut.self, from: data))
    }

    /// The same for a key the panel could not name.
    func testDecodingRefusesAStoredShortcutWithAnUnknownKey() {
        let data = Data(#"{"keyCode":65535,"modifiers":1}"#.utf8)
        XCTAssertThrowsError(try JSONDecoder().decode(QuickAskShortcut.self, from: data))
    }

    func testEverySupportedKeyHasANameOfItsOwn() {
        let keyCodes = QuickAskKeyName.supportedKeyCodes
        let names = keyCodes.compactMap(QuickAskKeyName.name(forKeyCode:))
        XCTAssertEqual(names.count, keyCodes.count)
        XCTAssertEqual(Set(names).count, names.count)
        XCTAssertTrue(names.allSatisfy { !$0.isEmpty })
    }

    func testEveryNamedKeyMakesAShortcut() {
        for keyCode in QuickAskKeyName.supportedKeyCodes {
            XCTAssertNoThrow(
                try QuickAskShortcut(keyCode: keyCode, modifiers: [.command]), "key \(keyCode)"
            )
        }
    }

    func testSpaceAndEscapeKeepTheirCarbonCodes() {
        XCTAssertEqual(QuickAskKeyName.name(forKeyCode: 49), "Space")
        XCTAssertEqual(QuickAskKeyName.name(forKeyCode: 53), "Escape")
        XCTAssertEqual(QuickAskKeyName.escapeKeyCode, 53)
        XCTAssertNil(QuickAskKeyName.name(forKeyCode: 63))
    }
}
