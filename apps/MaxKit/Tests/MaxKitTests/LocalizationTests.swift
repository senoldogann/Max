import Foundation
import XCTest
@testable import MaxKit

/// The Turkish String Catalogs cover every key, and verbatim text is never
/// looked up in a catalog.
final class LocalizationTests: XCTestCase {

    // MARK: - Catalog coverage

    func testMaxKitCatalogHasTurkishForEveryKey() throws {
        let strings = try catalogStrings(at: "Sources/MaxKit/Resources/Localizable.xcstrings")
        assertTurkishCoverage(strings, name: "MaxKit")
    }

    func testIOSCatalogHasTurkishForEveryKey() throws {
        let strings = try catalogStrings(at: "../ios/Localizable.xcstrings")
        assertTurkishCoverage(strings, name: "iOS")
    }

    func testMacCatalogHasTurkishForEveryKey() throws {
        let strings = try catalogStrings(at: "../mac/Localizable.xcstrings")
        assertTurkishCoverage(strings, name: "Mac")
    }

    func testAgentInfoPlistCatalogHasTurkishForEveryKey() throws {
        let strings = try catalogStrings(at: "../agent/InfoPlist.xcstrings")
        assertTurkishCoverage(strings, name: "MaxAgent InfoPlist")
    }

    // MARK: - Runtime resolution

    func testTurkishMessageResolvesFromMaxKitCatalog() {
        let resource = LocalizedStringResource(
            "Message", locale: Locale(identifier: "tr"), bundle: .module
        )
        XCTAssertEqual(String(localized: resource), "Mesaj Gönder")
    }

    func testTurkishPluralResolvesFromMaxKitCatalog() {
        // The resource's locale picks the language; String(localized:bundle:locale:)
        // would only format the number and keep the machine's language.
        let turkish = Locale(identifier: "tr")
        let one = String(localized: LocalizedStringResource("\(1) min ago", locale: turkish, bundle: .module))
        XCTAssertEqual(one, "1 dk önce")
        let many = String(localized: LocalizedStringResource("\(3) min ago", locale: turkish, bundle: .module))
        XCTAssertEqual(many, "3 dk önce")
    }

    func testVerbatimTextIsNotLookedUp() {
        // "Message" has a Turkish value in the catalog; verbatim text
        // must still come back exactly as the owner wrote it.
        XCTAssertEqual(MaxTheme.verbatimString("Message"), "Message")
        XCTAssertEqual(
            MaxTheme.verbatimString("A goal only the owner knows"),
            "A goal only the owner knows"
        )
    }

    // MARK: - Helpers

    /// The MaxKit package root, derived from this file's location.
    private var packageRoot: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
    }

    private func catalogStrings(at relativePath: String) throws -> [String: Any] {
        let url = packageRoot.appendingPathComponent(relativePath)
        let data = try Data(contentsOf: url)
        let json = try JSONSerialization.jsonObject(with: data)
        guard let catalog = json as? [String: Any],
            let strings = catalog["strings"] as? [String: Any]
        else {
            XCTFail("Could not read the catalog at \(url.path)")
            return [:]
        }
        return strings
    }

    /// Every key needs a non-empty Turkish value, either as a plain
    /// string unit or as one/other plural variations.
    private func assertTurkishCoverage(_ strings: [String: Any], name: String) {
        XCTAssertFalse(strings.isEmpty, "\(name) catalog has no keys")
        var missing: [String] = []
        for (key, entry) in strings {
            guard let entry = entry as? [String: Any],
                let localizations = entry["localizations"] as? [String: Any],
                let turkish = localizations["tr"] as? [String: Any]
            else {
                missing.append(key)
                continue
            }
            if let unit = turkish["stringUnit"] as? [String: Any],
                let value = unit["value"] as? String, !value.isEmpty
            {
                continue
            }
            if hasPluralValues(turkish) { continue }
            missing.append(key)
        }
        XCTAssertTrue(
            missing.isEmpty,
            "\(name) catalog is missing Turkish for: \(missing.sorted().joined(separator: ", "))"
        )
    }

    private func hasPluralValues(_ turkish: [String: Any]) -> Bool {
        guard let variations = turkish["variations"] as? [String: Any],
            let plural = variations["plural"] as? [String: Any]
        else { return false }
        for form in ["one", "other"] {
            guard let entry = plural[form] as? [String: Any],
                let unit = entry["stringUnit"] as? [String: Any],
                let value = unit["value"] as? String, !value.isEmpty
            else { return false }
        }
        return true
    }
}
