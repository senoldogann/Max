#if os(macOS)
    import XCTest

    /// The inspector of `docs/mac-design.md` step 4 (task 265): the
    /// header, the four segments in order, segment switching by click
    /// and keyboard, `Esc` and the close `x`, the segment remembered
    /// when the panel reopens, and an approval decided from the
    /// Approvals segment once its chat card is off screen (decision
    /// 3319). Identifiers and selection state only, never words; the
    /// per-segment screenshots are the tour's (`MaxMacTourUITests`).
    ///
    /// The segment test runs in the shared chat phase. The approval
    /// test needs the approvals fixture, so it runs only with
    /// `MAX_E2E_APPROVALS=1`, like `MaxMacApprovalUITests`. A waiting
    /// notification's click itself cannot be driven from XCUITest; it
    /// lands through the same open-on-row path the activity row uses,
    /// which the approval test walks.
    final class MaxMacInspectorUITests: XCTestCase {

        override func setUpWithError() throws {
            continueAfterFailure = false
        }

        /// ⌘I opens the panel on its header; each segment shows its own
        /// content; ⌥⌘2 picks Approvals from the keyboard; `Esc`
        /// closes and the status pill returns; reopening remembers the
        /// segment; the close `x` closes.
        @MainActor
        func testInspectorSegmentsSwitchAndClose() throws {
            let app = E2EHarness.launch(
                dataDirectory: try E2EHarness.requireDataDirectory()
            )
            XCTAssertTrue(
                E2EHarness.composer(in: app).waitForExistence(timeout: 20),
                "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
            )

            app.typeKey("i", modifierFlags: .command)
            assertExists("inspector-header", in: app)
            assertExists("inspector-rename", in: app)
            XCTAssertFalse(
                E2EHarness.element("inspector-status", in: app).exists,
                "inspector header shows a connection status while connected"
            )
            XCTAssertTrue(
                app.buttons["mac-status-pill"].waitForNonExistence(timeout: 10),
                "status pill stayed over the chat with the inspector open"
            )

            // Activity first in the bar: the schedules summary heads it.
            clickSegment("inspector-segment-activity", in: app)
            assertSelected("inspector-segment-activity", in: app)
            assertExists("inspector-schedules-summary", in: app)
            assertExists("inspector-see-all-schedules", in: app)

            clickSegment("inspector-segment-live", in: app)
            assertSelected("inspector-segment-live", in: app)
            assertExists("inspector-live", in: app)
            assertExists("inspector-open-browser", in: app)

            clickSegment("inspector-segment-memory", in: app)
            assertSelected("inspector-segment-memory", in: app)
            assertExists("memory-card-soul", in: app)
            assertExists("memory-card-memory", in: app)

            // ⌥⌘2 is Approvals, in segment order.
            app.typeKey("2", modifierFlags: [.command, .option])
            assertSelected("inspector-segment-approvals", in: app)
            assertExists(E2EHarness.ID.askFirstSwitch, in: app)
            assertExists("inspector-approvals", in: app)

            app.typeKey(.escape, modifierFlags: [])
            XCTAssertTrue(
                element("inspector-header", in: app).waitForNonExistence(timeout: 10),
                "Esc did not close the inspector"
            )
            XCTAssertTrue(
                app.buttons["mac-status-pill"].waitForExistence(timeout: 10),
                "status pill did not return when the inspector closed"
            )

            // The window remembers its segment: Approvals again.
            app.typeKey("i", modifierFlags: .command)
            assertExists("inspector-header", in: app)
            assertSelected("inspector-segment-approvals", in: app)

            let close = app.buttons["inspector-close"].firstMatch
            XCTAssertTrue(close.waitForExistence(timeout: 10), "no inspector close x")
            E2EHarness.activate(close)
            XCTAssertTrue(
                element("inspector-header", in: app).waitForNonExistence(timeout: 10),
                "the close x did not close the inspector"
            )
        }

        @MainActor
        func testIdentityCardsStayCompactAndOpenMemory() throws {
            let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
            E2EHarness.requireConnected(E2EHarness.composer(in: app), what: "the composer", in: app)
            app.typeKey("i", modifierFlags: .command)
            clickSegment("inspector-segment-memory", in: app)
            E2EHarness.assertCompactMemoryCards(in: app)
        }

        /// Each memory card opens its viewer on the first click,
        /// at once, even while its document may still be loading
        /// (task 853): the viewer identifier appears with no second
        /// click, and Done closes it for the next card.
        @MainActor
        func testMemoryCardsOpenViewerOnFirstClick() throws {
            let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
            E2EHarness.requireConnected(E2EHarness.composer(in: app), what: "the composer", in: app)
            app.typeKey("i", modifierFlags: .command)
            clickSegment("inspector-segment-memory", in: app)
            for file in ["identity", "soul", "memory"] {
                let card = app.buttons["memory-card-\(file)"].firstMatch
                XCTAssertTrue(card.waitForExistence(timeout: 10), "no \(file) card")
                E2EHarness.activate(card)
                let viewer = element("memory-viewer-\(file)", in: app)
                XCTAssertTrue(
                    viewer.waitForExistence(timeout: 2),
                    "the \(file) viewer did not open on the first click"
                )
                // Edit is offered once in every file's viewer, not in
                // its more menu as well (task 905).
                E2EHarness.assertMemoryViewerOffersEditOnce(in: app)
                let done = app.buttons["memory-viewer-done"].firstMatch
                XCTAssertTrue(done.waitForExistence(timeout: 5), "no Done in the \(file) viewer")
                E2EHarness.activate(done)
                XCTAssertTrue(
                    viewer.waitForNonExistence(timeout: 5),
                    "the \(file) viewer stayed after Done"
                )
            }
        }

        /// An approval waiting in another chat is decided from the
        /// Approvals segment: while its card is on screen in its own
        /// chat the segment stands down for it (the note shows, no
        /// Allow row); from a new chat the row is there and Allow
        /// settles it. The activity row for a waiting approval opens
        /// the segment on its row, the notification click's path.
        @MainActor
        func testApprovalDecidedFromInspectorSegment() throws {
            let flag = ProcessInfo.processInfo.environment["MAX_E2E_APPROVALS"] ?? ""
            try XCTSkipUnless(flag == "1", "MAX_E2E_APPROVALS is not 1; not this test's phase.")
            let app = E2EHarness.launch(
                dataDirectory: try E2EHarness.requireDataDirectory()
            )
            XCTAssertTrue(
                E2EHarness.composer(in: app).waitForExistence(timeout: 20),
                "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
            )
            E2EHarness.turnOnAskFirst(in: app)

            let composer = E2EHarness.composer(in: app)
            E2EHarness.activate(composer)
            composer.typeText(E2EHarness.outgoingText)
            let send = app.buttons[E2EHarness.ID.send]
            XCTAssertTrue(send.waitForExistence(timeout: 5), "send button missing")
            E2EHarness.activate(send)
            XCTAssertTrue(
                app.buttons[E2EHarness.ID.approvalCardAllow].waitForExistence(timeout: 15),
                "the approval card did not appear in the chat"
            )

            // The card is on screen, so the segment lists no row for it.
            clickSegment("inspector-segment-approvals", in: app)
            assertExists("approval-on-screen-note", in: app)
            XCTAssertFalse(
                app.buttons[E2EHarness.ID.approvalRowAllow].exists,
                "the segment duplicated the approval card on screen"
            )

            // From a new chat the card is off screen and the row decides.
            E2EHarness.startNewChat(in: app)
            assertExists("approval-row-card", in: app)
            let allow = app.buttons[E2EHarness.ID.approvalRowAllow].firstMatch
            XCTAssertTrue(
                allow.waitForExistence(timeout: 15),
                "the waiting approval did not reach the Approvals segment"
            )
            E2EHarness.activate(allow)
            XCTAssertTrue(
                allow.waitForNonExistence(timeout: 15),
                "the approval row stayed after Allow"
            )
        }

        // MARK: - Helpers

        @MainActor
        private func element(_ identifier: String, in app: XCUIApplication) -> XCUIElement {
            app.descendants(matching: .any)[identifier].firstMatch
        }

        @MainActor
        private func assertExists(_ identifier: String, in app: XCUIApplication) {
            XCTAssertTrue(
                element(identifier, in: app).waitForExistence(timeout: 15),
                "'\(identifier)' did not appear. Accessibility tree:\n\(app.debugDescription)"
            )
        }

        @MainActor
        private func assertSelected(_ identifier: String, in app: XCUIApplication) {
            let segment = app.buttons[identifier].firstMatch
            XCTAssertTrue(
                segment.waitForExistence(timeout: 10),
                "the inspector segment '\(identifier)' is missing"
            )
            XCTAssertTrue(
                segment.isSelected,
                "the inspector segment '\(identifier)' is not the selected one"
            )
        }

        @MainActor
        private func clickSegment(_ identifier: String, in app: XCUIApplication) {
            let segment = app.buttons[identifier].firstMatch
            XCTAssertTrue(
                segment.waitForExistence(timeout: 10),
                "the inspector segment '\(identifier)' is missing"
            )
            E2EHarness.activate(segment)
        }
    }
#endif
