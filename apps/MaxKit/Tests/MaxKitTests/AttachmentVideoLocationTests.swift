import Foundation
import XCTest

@testable import MaxKit

/// Task 646: the GPS fixture the 574 review asked for. Preparation
/// claimed to strip a clip's location before upload, with only the
/// metadata name rules unit-tested; this proves it end to end on a
/// clip that really carries location.
final class AttachmentVideoLocationTests: XCTestCase {

    /// `Fixtures/gps-location.mov` is a generated one-second clip,
    /// no personal footage: ffmpeg's testsrc at 128x96 with a
    /// QuickTime `©xyz` location item
    /// (`-metadata location="+37.331800-122.031200/"`). It is read
    /// from disk by path, as the other fixtures are, so it is not
    /// a bundle resource.
    func testExportDropsTheFixturesLocation() async throws {
        let fixture = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("Fixtures/gps-location.mov")
        let picked = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + "-gps-location.mov")
        try FileManager.default.copyItem(at: fixture, to: picked)
        defer { try? FileManager.default.removeItem(at: picked) }

        // The fixture really carries location, by the same check
        // preparation applies to its export, and in its bytes.
        let carries = await clipCarriesLocationMetadata(picked)
        XCTAssertTrue(carries, "the fixture lost its location item")
        XCTAssertTrue(
            try Data(contentsOf: picked).range(of: Data("37.331800".utf8)) != nil
        )

        let result = await preparePickedAttachment(
            PickedAttachment(name: "gps-location.mov", data: Data(), sourceURL: picked),
            limits: .fallback
        )
        let prepared = try result.get()
        XCTAssertEqual(prepared.kind, .video)
        let output = try XCTUnwrap(prepared.fileURL)
        defer { try? FileManager.default.removeItem(at: output) }

        // The prepared clip carries no location metadata, and the
        // coordinate itself is nowhere in its bytes.
        let outputCarries = await clipCarriesLocationMetadata(output)
        XCTAssertFalse(outputCarries, "the export kept location metadata")
        XCTAssertNil(
            try Data(contentsOf: output).range(of: Data("37.331800".utf8))
        )
        XCTAssertNil(
            try Data(contentsOf: output).range(of: Data("122.031200".utf8))
        )
    }
}
