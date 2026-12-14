import Foundation
import XCTest
@testable import MaxKit

final class AppVersionTests: XCTestCase {

    /// A bundle that carries both Info.plist values gives the version and the
    /// build the About screen shows.
    func testCompleteInfoPlistGivesTheVersionAndBuild() {
        let version = appVersion(version: "0.1.0", build: "7")

        XCTAssertEqual(version, AppVersion(version: "0.1.0", build: "7"))
    }

    /// Either value missing leaves no version to show: About says it does not
    /// know instead of inventing a number.
    func testMissingValueGivesNoVersion() {
        XCTAssertNil(appVersion(version: nil, build: "7"))
        XCTAssertNil(appVersion(version: "0.1.0", build: nil))
        XCTAssertNil(appVersion(version: "", build: "7"))
        XCTAssertNil(appVersion(version: "0.1.0", build: ""))
    }

    /// The reader takes both values from an app bundle's Info.plist, and says
    /// there is none when the bundle carries neither.
    func testReaderUsesTheBundlesInfoPlist() throws {
        let complete = try fixtureBundle(version: "1.2.3", build: "45")
        XCTAssertEqual(readAppVersion(in: complete), AppVersion(version: "1.2.3", build: "45"))

        let unversioned = try fixtureBundle(version: nil, build: nil)
        XCTAssertNil(readAppVersion(in: unversioned))
    }

    /// Without a client Max is not running, so About reads the engine version
    /// as unavailable instead of staying on its checking state.
    func testNoClientHasNoEngineVersion() async {
        let version = await readEngineVersion(nil)

        XCTAssertEqual(version, .unavailable)
    }

    /// A bundle over a temporary folder whose Info.plist carries the given
    /// version fields, removed after the test.
    private func fixtureBundle(version: String?, build: String?) throws -> Bundle {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("MaxAppVersionTests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }

        var entries = "<key>CFBundleName</key><string>Max</string>"
        if let version {
            entries += "<key>CFBundleShortVersionString</key><string>\(version)</string>"
        }
        if let build {
            entries += "<key>CFBundleVersion</key><string>\(build)</string>"
        }
        let plist = """
            <?xml version="1.0" encoding="UTF-8"?>
            <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
            <plist version="1.0"><dict>\(entries)</dict></plist>
            """
        try plist.write(
            to: folder.appendingPathComponent("Info.plist"), atomically: true, encoding: .utf8
        )
        return try XCTUnwrap(Bundle(url: folder))
    }
}
