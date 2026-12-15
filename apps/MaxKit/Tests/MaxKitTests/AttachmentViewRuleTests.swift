import XCTest
@testable import MaxKit

/// The composer's send rule with attachments: text or a ready chip
/// sends, and a chip that is preparing, uploading or failed blocks
/// the send until it is ready, retried or removed.
final class AttachmentViewRuleTests: XCTestCase {

    func testEmptyDraftWithoutAttachmentsDoesNotSend() {
        XCTAssertFalse(
            ComposerSendRule.canSend(text: "", readyAttachments: 0, blockingAttachments: 0)
        )
        XCTAssertFalse(
            ComposerSendRule.canSend(text: "  \n ", readyAttachments: 0, blockingAttachments: 0)
        )
    }

    func testReadyAttachmentSendsWithEmptyText() {
        XCTAssertTrue(
            ComposerSendRule.canSend(text: "", readyAttachments: 1, blockingAttachments: 0)
        )
        XCTAssertTrue(
            ComposerSendRule.canSend(text: "  ", readyAttachments: 5, blockingAttachments: 0)
        )
    }

    func testTextSendsBesideReadyAttachments() {
        XCTAssertTrue(
            ComposerSendRule.canSend(text: "look", readyAttachments: 0, blockingAttachments: 0)
        )
        XCTAssertTrue(
            ComposerSendRule.canSend(text: "look", readyAttachments: 2, blockingAttachments: 0)
        )
    }

    func testBlockingChipStopsEverySend() {
        XCTAssertFalse(
            ComposerSendRule.canSend(text: "look", readyAttachments: 0, blockingAttachments: 1)
        )
        XCTAssertFalse(
            ComposerSendRule.canSend(text: "", readyAttachments: 2, blockingAttachments: 1)
        )
        XCTAssertFalse(
            ComposerSendRule.canSend(text: "look", readyAttachments: 2, blockingAttachments: 1)
        )
    }
}
