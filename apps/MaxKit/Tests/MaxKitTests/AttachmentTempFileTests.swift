import Foundation
import XCTest

@testable import MaxKit

/// Task 574 patch B review: discarding a chip deletes only the
/// copy the picker made, never a file that merely lives in the
/// shared temporary directory.
final class AttachmentTempFileTests: XCTestCase {
    func testOnlyThePickersOwnCopyIsOwned() {
        let temp = FileManager.default.temporaryDirectory
        XCTAssertTrue(isOwnedTempFile(
            temp.appendingPathComponent("max-picked-video-\(UUID().uuidString)-clip.mp4")
        ))
        XCTAssertFalse(isOwnedTempFile(temp.appendingPathComponent("clip.mp4")))
    }
}
