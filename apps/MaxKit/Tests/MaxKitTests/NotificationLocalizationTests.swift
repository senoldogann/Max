import Foundation
import UserNotifications
import XCTest
@testable import MaxKit

/// The notification code's words come from the catalog each lookup reads
/// (task 461). Review of PR 552, finding 2: the reply action's "Reply",
/// "Send" and "Answer Max" were looked up in the iOS and Mac apps' own
/// catalogs, which did not have them, while their Turkish sat unused in
/// MaxKit's; `LocalizationTests` only checks keys a catalog already has,
/// so nothing failed. This reads the lookups out of the source and checks
/// each against the catalog it names: the app's own, the table it names,
/// or MaxKit's table for `bundle: .module`.
final class NotificationLocalizationTests: XCTestCase {
    private struct Source {
        let path: String
        let catalog: String
        /// A `table:` argument's identifier and the catalog it names.
        var tables: [String: String] = [:]
    }

    private static let kitCatalog = "Sources/MaxKit/Resources/Localizable.xcstrings"
    private static let iosCatalog = "../ios/Localizable.xcstrings"
    private static let iosPushTable = ["table": "../ios/PushMessages.xcstrings"]
    private static let macCatalog = "../mac/Localizable.xcstrings"

    private static let sources: [Source] = [
        Source(path: "../ios/Push/PushRegistrar.swift", catalog: NotificationLocalizationTests.iosCatalog, tables: NotificationLocalizationTests.iosPushTable),
        Source(path: "../ios/Push/PushRegistrar+Responses.swift", catalog: NotificationLocalizationTests.iosCatalog, tables: NotificationLocalizationTests.iosPushTable),
        Source(path: "../mac/ApprovalNotifier.swift", catalog: NotificationLocalizationTests.macCatalog),
        Source(path: "../mac/ApprovalNotifier+Responses.swift", catalog: NotificationLocalizationTests.macCatalog),
        Source(path: "../mac/RunNotifier.swift", catalog: NotificationLocalizationTests.macCatalog),
        Source(path: "Sources/MaxKit/Push/NotificationReplies.swift", catalog: NotificationLocalizationTests.kitCatalog),
        Source(path: "Sources/MaxKit/Push/NotificationReplyNotice.swift", catalog: NotificationLocalizationTests.kitCatalog),
    ]

    func testEveryKeyTheNotificationCodeUsesIsInTheCatalogItReads() throws {
        var checked = 0
        for source in Self.sources {
            let text = try String(contentsOf: packageRoot.appendingPathComponent(source.path), encoding: .utf8)
            for lookup in localizedLookups(in: text) {
                let catalogPath = try catalog(for: lookup, in: source)
                let strings = try catalogStrings(at: catalogPath)
                XCTAssertTrue(
                    hasTurkish(strings, key: lookup.key),
                    "\(source.path) looks up “\(lookup.key)” in \(catalogPath), which has no Turkish for it"
                )
                checked += 1
            }
        }
        // The reply action's three keys and the notice's four at least.
        XCTAssertGreaterThanOrEqual(checked, 7, "The scan found too few lookups to be reading the code")
    }

    func testTheReplyActionsWordsAreTranslatedWhereTheActionReadsThem() {
        let turkish = Locale(identifier: "tr")
        for (key, table) in notificationReplyActionKeys {
            let resolved = String(
                localized: LocalizedStringResource(
                    String.LocalizationValue(key), table: table, locale: turkish, bundle: .module
                )
            )
            XCTAssertNotEqual(resolved, key, "“\(key)” has no Turkish in MaxKit's \(table) table")
        }
    }

    /// Review of PR 552, finding 1: the reply ran from a locked iPhone,
    /// because its action had no options while Allow and Deny require an
    /// unlocked device.
    func testTheReplyNeedsAnUnlockedDeviceAndStaysInTheBackground() {
        let action = notificationReplyAction()
        XCTAssertEqual(action.identifier, notificationReplyActionID)
        XCTAssertTrue(action.options.contains(.authenticationRequired))
        XCTAssertFalse(action.options.contains(.foreground))
    }

    // MARK: - Reading the lookups

    private struct Lookup {
        let key: String
        /// The rest of the call after the key, as written.
        let arguments: String
    }

    private func catalog(for lookup: Lookup, in source: Source) throws -> String {
        if lookup.arguments.contains("bundle: .module") { return Self.kitTable(in: lookup.arguments) }
        guard let range = lookup.arguments.range(of: "table:") else { return source.catalog }
        let identifier = lookup.arguments[range.upperBound...]
            .trimmingCharacters(in: .whitespaces)
            .prefix { $0.isLetter || $0.isNumber || $0 == "_" }
        return try XCTUnwrap(
            source.tables[String(identifier)], "\(source.path) names an unknown table \(identifier)"
        )
    }

    /// The MaxKit table a `bundle: .module` lookup names with a literal
    /// `table: "…"`, or `Localizable` when it names none.
    private static func kitTable(in arguments: String) -> String {
        guard let range = arguments.range(of: "table: \"") else { return kitCatalog }
        let name = arguments[range.upperBound...].prefix { $0 != "\"" }
        return "Sources/MaxKit/Resources/\(name).xcstrings"
    }

    /// Every `String(localized: "…")` and `LocalizedStringResource("…")`
    /// with a literal key. An interpolation reads as `%@`, the form the
    /// catalog keys a string argument under.
    private func localizedLookups(in text: String) -> [Lookup] {
        let characters = Array(text)
        let openers = [["String(", "localized:", "\""], ["LocalizedStringResource(", "\""]]
        var lookups: [Lookup] = []
        var index = 0
        while index < characters.count {
            guard let keyStart = openers.lazy.compactMap({ self.match($0, in: characters, at: index) }).first
            else {
                index += 1
                continue
            }
            let (key, afterKey) = literal(in: characters, from: keyStart)
            lookups.append(Lookup(key: key, arguments: restOfCall(in: characters, from: afterKey)))
            index = afterKey
        }
        return lookups
    }

    /// The index after these tokens when they start at `index`, with any
    /// whitespace or line breaks between them, as a call split over lines.
    private func match(_ tokens: [String], in characters: [Character], at index: Int) -> Int? {
        var position = index
        for (number, token) in tokens.enumerated() {
            if number > 0 {
                while position < characters.count, characters[position].isWhitespace { position += 1 }
            }
            let expected = Array(token)
            guard position + expected.count <= characters.count,
                Array(characters[position..<(position + expected.count)]) == expected
            else { return nil }
            position += expected.count
        }
        return position
    }

    /// The string literal starting after its opening quote, and the index
    /// after its closing quote.
    private func literal(in characters: [Character], from start: Int) -> (String, Int) {
        var key = ""
        var index = start
        while index < characters.count {
            let character = characters[index]
            if character == "\"" { return (key, index + 1) }
            if character == "\\", index + 1 < characters.count {
                let next = characters[index + 1]
                if next == "(" {
                    var depth = 0
                    index += 1
                    repeat {
                        if characters[index] == "(" { depth += 1 }
                        if characters[index] == ")" { depth -= 1 }
                        index += 1
                    } while depth > 0 && index < characters.count
                    key += "%@"
                    continue
                }
                key.append(next == "n" ? "\n" : next)
                index += 2
                continue
            }
            key.append(character)
            index += 1
        }
        return (key, index)
    }

    /// The call's remaining arguments, up to its closing parenthesis.
    private func restOfCall(in characters: [Character], from start: Int) -> String {
        var depth = 1
        var index = start
        while index < characters.count {
            if characters[index] == "(" { depth += 1 }
            if characters[index] == ")" {
                depth -= 1
                if depth == 0 { break }
            }
            index += 1
        }
        return String(characters[start..<index])
    }

    // MARK: - Catalogs

    /// A key with a Turkish value. English may be absent: the key is the
    /// English, as Xcode writes the source language.
    private func hasTurkish(_ strings: [String: Any], key: String) -> Bool {
        guard let entry = strings[key] as? [String: Any],
            let localizations = entry["localizations"] as? [String: Any],
            let turkish = localizations["tr"] as? [String: Any]
        else { return false }
        if let unit = turkish["stringUnit"] as? [String: Any] {
            return !((unit["value"] as? String) ?? "").isEmpty
        }
        return turkish["variations"] != nil
    }

    private var packageRoot: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
    }

    private func catalogStrings(at relativePath: String) throws -> [String: Any] {
        let data = try Data(contentsOf: packageRoot.appendingPathComponent(relativePath))
        let json = try JSONSerialization.jsonObject(with: data)
        return try XCTUnwrap((json as? [String: Any])?["strings"] as? [String: Any])
    }
}
