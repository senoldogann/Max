import Foundation
import XCTest
@testable import MaxKit

/// The Turkish String Catalogs cover every key, and verbatim text is never
/// looked up in a catalog.
final class LocalizationTests: XCTestCase {

    // MARK: - Catalog coverage

    /// MaxKit keeps one table per feature (task 647); every one of them is covered.
    func testMaxKitCatalogHasTurkishForEveryKey() throws {
        let folder = packageRoot.appendingPathComponent("Sources/MaxKit/Resources")
        let tables = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "xcstrings" }
            .map(\.lastPathComponent)
            .sorted()
        XCTAssertTrue(tables.contains("Shared.xcstrings"), "Expected MaxKit's tables, found \(tables)")
        for table in tables {
            let strings = try catalogStrings(at: "Sources/MaxKit/Resources/\(table)")
            assertTurkishCoverage(strings, name: "MaxKit \(table)")
        }
    }

    func testMaxKitShareCatalogHasTurkishForEveryKey() throws {
        let strings = try catalogStrings(
            at: "Sources/MaxKitShare/Resources/Localizable.xcstrings"
        )
        assertTurkishCoverage(strings, name: "MaxKitShare")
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

    /// Task 390: each side's update message exists in English and
    /// Turkish on both apps — the shared MaxKit sentence a 426 shows
    /// and the iOS update-needed screen now also shows (task 500:
    /// one sentence per side), and the Mac update screen's titles and
    /// messages.
    func testEachSidesUpdateMessageExistsInEnglishAndTurkishOnBothApps() throws {
        let catalogs: [(path: String, keys: [String])] = [
            (
                "Sources/MaxKit/Resources/API.xcstrings",
                [
                    "Update this app: maxd no longer speaks API version %lld.",
                    "Update Max on the Mac: maxd no longer speaks API version %lld.",
                ]
            ),
            (
                "../mac/Localizable.xcstrings",
                [
                    "Update this app",
                    "This copy of Max is older than the one running in the "
                        + "background. Install the latest Max, then try again.",
                    "Max needs an update",
                    "Max updates itself in the background. Try again in a moment.",
                ]
            ),
        ]
        for catalog in catalogs {
            let strings = try catalogStrings(at: catalog.path)
            for key in catalog.keys {
                for language in ["en", "tr"] {
                    let value = localizedValue(
                        strings: strings, key: key, language: language
                    )
                    XCTAssertFalse(
                        value?.isEmpty ?? true,
                        "\(catalog.path) is missing \(language) for “\(key)”"
                    )
                }
            }
        }
    }

    private func localizedValue(
        strings: [String: Any], key: String, language: String
    ) -> String? {
        guard let entry = strings[key] as? [String: Any],
            let localizations = entry["localizations"] as? [String: Any],
            let localization = localizations[language] as? [String: Any],
            let unit = localization["stringUnit"] as? [String: Any]
        else { return nil }
        return unit["value"] as? String
    }

    // MARK: - Runtime resolution

    func testTurkishMessageResolvesFromMaxKitCatalog() {
        let resource = LocalizedStringResource(
            "Message", table: "Shared", locale: Locale(identifier: "tr"), bundle: .module
        )
        XCTAssertEqual(String(localized: resource), "Mesaj")
    }

    /// Task 900: the owner saw the Needs you empty state in English on a
    /// Turkish iPhone. Its title and helper line resolve from the NeedsYou
    /// table, and the Mac sheet's Close has a Turkish value in the Mac
    /// catalog (it had none, so it fell back to English too).
    func testNeedsYouEmptyStateResolvesInTurkish() throws {
        let turkish = Locale(identifier: "tr")
        let title = LocalizedStringResource(
            "Nothing waits on you", table: "NeedsYou", locale: turkish, bundle: .module
        )
        XCTAssertEqual(String(localized: title), "Seni bekleyen bir şey yok")
        let message = LocalizedStringResource(
            "Approvals, questions and blocked runs will show up here when they need you.",
            table: "NeedsYou", locale: turkish, bundle: .module
        )
        XCTAssertEqual(
            String(localized: message),
            "Onaylar, sorular ve engellenen işler sana ihtiyaç duyduğunda burada görünür."
        )
        let mac = try catalogStrings(at: "../mac/Localizable.xcstrings")
        XCTAssertEqual(localizedValue(strings: mac, key: "Close", language: "tr"), "Kapat")
    }

    func testTurkishPluralResolvesFromMaxKitCatalog() {
        // The resource's locale picks the language; String(localized:bundle:locale:)
        // would only format the number and keep the machine's language.
        let turkish = Locale(identifier: "tr")
        let one = String(localized: LocalizedStringResource("\(1) min ago", table: "Shared", locale: turkish, bundle: .module))
        XCTAssertEqual(one, "1 dk önce")
        let many = String(localized: LocalizedStringResource("\(3) min ago", table: "Shared", locale: turkish, bundle: .module))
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

    // MARK: - Turkish copy rules

    func testTurkishUsesTheCurlyApostrophe() throws {
        let offenders = try shippedTurkishValues().filter { $0.value.contains("'") }
        XCTAssertTrue(offenders.isEmpty, "Use ’ (U+2019), not ', in:\n\(describe(offenders))")
    }

    func testTurkishCallsMemoryHafiza() throws {
        let offenders = try shippedTurkishValues().filter {
            $0.value.contains("Bellek") || $0.value.contains("Belleğ")
        }
        XCTAssertTrue(offenders.isEmpty, "Memory is “Hafıza”, not “Bellek”, in:\n\(describe(offenders))")
    }

    func testTurkishHasNoEngineJargon() throws {
        let jargon = try NSRegularExpression(pattern: #"\b(?:maxd|HTTP)\b"#, options: [.caseInsensitive])
        let offenders = try shippedTurkishValues().filter { !matches(jargon, in: $0.value).isEmpty }
        XCTAssertTrue(offenders.isEmpty, "Say “Max”, never maxd or HTTP, in:\n\(describe(offenders))")
    }

    func testTurkishNeverGluesASuffixToAPlaceholder() throws {
        // "%@'da" is wrong for most values ("09:30'de", "github.io'da"):
        // the sentence has to be rephrased so no suffix follows a placeholder.
        let glued = try NSRegularExpression(pattern: #"%(?:\d+\$)?(?:@|lld|ld|d)['’]"#)
        let offenders = try shippedTurkishValues().filter { !matches(glued, in: $0.value).isEmpty }
        XCTAssertTrue(offenders.isEmpty, "Rephrase instead of a suffix after a placeholder in:\n\(describe(offenders))")
    }

    func testTurkishAddressesTheOwnerAsSen() throws {
        // Plural "you" endings anywhere in a word: Mac'inizden, Onayınız, hesaplarınızla.
        let pluralYou = try NSRegularExpression(pattern: #"\w*(?:iniz|ınız|unuz|ünüz)\w*"#)
        let pronoun = try NSRegularExpression(
            pattern: #"\b(?:siz|sizin|size|sizi|sizde|sizden|sizinle)\b"#, options: [.caseInsensitive]
        )
        // Formal imperatives: "-yin" after a vowel anywhere (deneyin, tarayın),
        // "-in" after a consonant when it ends a sentence (kurun., izin verin.).
        let imperative = try NSRegularExpression(
            pattern: #"\b\w+(?:yin|yın|yun|yün)\b|\b\w+(?:in|ın|un|ün)(?=\.(?:\s|$))"#
        )
        // Informal "you" in the present ends in -sin: değiştirebilirsin, edebilirsin.
        let informalPresent = try NSRegularExpression(pattern: #"s(?:in|ın|un|ün)$"#)
        var offenders: [CatalogValue] = []
        for item in try shippedTurkishValues() {
            let formal = matches(pluralYou, in: item.value) + matches(pronoun, in: item.value)
                + matches(imperative, in: item.value).filter {
                    !Self.informalWords.contains($0) && matches(informalPresent, in: $0).isEmpty
                }
            if !formal.isEmpty { offenders.append(item) }
        }
        XCTAssertTrue(offenders.isEmpty, "Address the owner as “sen” in:\n\(describe(offenders))")
    }

    /// Informal words the formal-imperative pattern would otherwise flag.
    private static let informalWords: Set<String> = [
        "Onayın",  // "your approval" (informal possessive), as in "Onayın bekleniyor"
        "dokun",  // "tap", the informal imperative of dokunmak
        "durdurdun",  // "you stopped", informal past tense
        "ayın",  // "of the month" (genitive of ay), as in "Her ayın 5. günü"
    ]

    // MARK: - Helpers

    /// One Turkish value from a shipped catalog, with where it came from.
    private struct CatalogValue {
        let catalog: String
        let key: String
        let value: String
    }

    private struct Catalog: Decodable {
        let strings: [String: CatalogEntry]
    }

    private struct CatalogEntry: Decodable {
        let localizations: [String: CatalogLocalization]?
    }

    /// A plain value, plural or device variations, or substitutions, nested as Xcode writes them.
    private struct CatalogLocalization: Decodable {
        let stringUnit: CatalogStringUnit?
        let variations: [String: [String: CatalogLocalization]]?
        let substitutions: [String: CatalogLocalization]?
    }

    private struct CatalogStringUnit: Decodable {
        let value: String
    }

    /// Every String Catalog the apps ship: MaxKit's, MaxKitShare's, the iOS
    /// and Mac apps' and MaxAgent's.
    private func shippedCatalogURLs() throws -> [URL] {
        let folders = [
            "Sources/MaxKit/Resources", "Sources/MaxKitShare/Resources",
            "../ios", "../mac", "../agent", "../widgets",
        ]
        let urls = try folders.flatMap { folder in
            try FileManager.default.contentsOfDirectory(
                at: packageRoot.appendingPathComponent(folder), includingPropertiesForKeys: nil
            ).filter { $0.pathExtension == "xcstrings" }
        }
        XCTAssertGreaterThanOrEqual(urls.count, 14, "Expected every shipped catalog, found \(urls.count)")
        return urls
    }

    private func shippedTurkishValues() throws -> [CatalogValue] {
        try shippedCatalogURLs().flatMap { url in
            let catalog = try JSONDecoder().decode(Catalog.self, from: Data(contentsOf: url))
            let name = url.deletingLastPathComponent().lastPathComponent + "/" + url.lastPathComponent
            return catalog.strings.sorted { $0.key < $1.key }.flatMap { key, entry in
                let turkish = entry.localizations?["tr"].map(values(in:)) ?? []
                return turkish.map { CatalogValue(catalog: name, key: key, value: $0) }
            }
        }
    }

    private func values(in localization: CatalogLocalization) -> [String] {
        let own = localization.stringUnit.map { [$0.value] } ?? []
        let varied = (localization.variations ?? [:]).values.flatMap { $0.values.flatMap(values(in:)) }
        let substituted = (localization.substitutions ?? [:]).values.flatMap(values(in:))
        return own + varied + substituted
    }

    private func matches(_ pattern: NSRegularExpression, in text: String) -> [String] {
        let range = NSRange(text.startIndex..., in: text)
        return pattern.matches(in: text, range: range).compactMap { match in
            Range(match.range, in: text).map { String(text[$0]) }
        }
    }

    private func describe(_ values: [CatalogValue]) -> String {
        values.map { "\($0.catalog) “\($0.key)”: \($0.value)" }.joined(separator: "\n")
    }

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
