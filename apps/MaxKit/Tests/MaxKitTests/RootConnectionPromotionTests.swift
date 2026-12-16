import XCTest
@testable import MaxKit

/// The root's reconnect promotion (task 728, item 2, from dot's audit
/// of main d7a237a5): the observer moved from the chat column to the
/// stable root, so recovery while Activity is on screen still
/// promotes. These pin the decision the root now observes.
final class RootConnectionPromotionTests: XCTestCase {

    func testALiveRootWhoseChatIsLostSwitchesOffline() {
        XCTAssertEqual(
            rootConnectionPromotion(isReady: true, isOffline: false, state: .lost),
            .switchToOffline
        )
    }

    func testStaleTokenAndUpdateNeededReconnectFromEitherRootState() {
        for state: ChatConnectionState in [.staleToken, .updateNeeded(.app)] {
            XCTAssertEqual(
                rootConnectionPromotion(isReady: true, isOffline: false, state: state),
                .reconnect
            )
            XCTAssertEqual(
                rootConnectionPromotion(isReady: false, isOffline: true, state: state),
                .reconnect
            )
        }
    }

    /// Recovery from Activity: the root is offline, the chat answers
    /// again, and the promotion fires without the chat column existing.
    func testAnOfflineChatThatAnswersAgainRecovers() {
        XCTAssertEqual(
            rootConnectionPromotion(isOffline: true, isConnected: true),
            .recoverOfflineChat
        )
        XCTAssertEqual(
            rootConnectionPromotion(isOffline: true, isConnected: false),
            .none
        )
        XCTAssertEqual(
            rootConnectionPromotion(isOffline: false, isConnected: true),
            .none
        )
    }

    func testLiveAndOtherRootStatesPromoteNothing() {
        XCTAssertEqual(
            rootConnectionPromotion(isReady: true, isOffline: false, state: .live),
            .none
        )
        XCTAssertEqual(
            rootConnectionPromotion(isReady: false, isOffline: true, state: .lost),
            .none
        )
        XCTAssertEqual(
            rootConnectionPromotion(isReady: false, isOffline: false, state: .lost),
            .none
        )
    }
}
