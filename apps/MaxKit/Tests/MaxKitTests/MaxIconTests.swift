import XCTest
@testable import MaxKit

final class MaxIconTests: XCTestCase {

    /// Every icon case must resolve to a shipped asset: an imageset with a Contents.json
    /// that lists its SVG, and the SVG itself.
    func testEveryIconResolvesToAnAsset() throws {
        let catalog = Self.assetCatalogURL

        for icon in MaxIcon.allCases {
            let imageset = catalog.appendingPathComponent("\(icon.assetName).imageset", isDirectory: true)
            let contentsURL = imageset.appendingPathComponent("Contents.json")
            let svgURL = imageset.appendingPathComponent("\(icon.assetName).svg")

            XCTAssertFalse(icon.assetName.isEmpty, "\(icon) has an empty asset name")
            XCTAssertTrue(
                FileManager.default.fileExists(atPath: contentsURL.path),
                "Missing Contents.json for \(icon.assetName)"
            )
            XCTAssertTrue(
                FileManager.default.fileExists(atPath: svgURL.path),
                "Missing SVG for \(icon.assetName)"
            )

            let data = try Data(contentsOf: contentsURL)
            let json = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            let images = json?["images"] as? [[String: Any]] ?? []
            let fileNames = images.compactMap { $0["filename"] as? String }
            XCTAssertTrue(
                fileNames.contains("\(icon.assetName).svg"),
                "Contents.json for \(icon.assetName) does not list its SVG"
            )
        }
    }

    /// Every shipped SVG carries the one bold stroke, matching
    /// `MaxIcon.strokeWidth`; `apps/scripts/regenerate-lucide-icons.py`
    /// rewrites them all when it changes.
    func testEveryIconCarriesTheBoldStroke() throws {
        XCTAssertEqual(MaxIcon.strokeWidth, 2.25)
        let catalog = Self.assetCatalogURL
        for icon in MaxIcon.allCases {
            let svgURL = catalog
                .appendingPathComponent("\(icon.assetName).imageset", isDirectory: true)
                .appendingPathComponent("\(icon.assetName).svg")
            let svg = try String(contentsOf: svgURL, encoding: .utf8)
            XCTAssertTrue(
                svg.contains("stroke-width=\"2.25\""),
                "\(icon.assetName) does not carry stroke-width 2.25"
            )
        }
    }

    #if canImport(UIKit)
    /// On Apple platforms the asset must also load from the MaxKit resource bundle.
    func testEveryIconLoadsFromTheResourceBundle() {
        for icon in MaxIcon.allCases {
            XCTAssertNotNil(
                UIImage(named: icon.assetName, in: .module, compatibleWith: nil),
                "\(icon.assetName) does not load from the MaxKit bundle"
            )
        }
    }
    #endif

    #if os(macOS)
    /// The menu bar glyph is an `NSImage` from the same bundle, sized to fit the bar.
    func testEveryIconLoadsAsASizedTemplateImageOnTheMac() {
        for icon in MaxIcon.allCases {
            let image = icon.templateImage(size: 16)
            XCTAssertEqual(image.size, NSSize(width: 16, height: 16), icon.assetName)
            XCTAssertTrue(image.isTemplate, icon.assetName)
        }
    }
    #endif

    /// Path of `Sources/MaxKit/Resources/Media.xcassets`, from this test file.
    private static var assetCatalogURL: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent() // MaxKitTests
            .deletingLastPathComponent() // Tests
            .deletingLastPathComponent() // MaxKit package root
            .appendingPathComponent("Sources/MaxKit/Resources/Media.xcassets", isDirectory: true)
    }
}
