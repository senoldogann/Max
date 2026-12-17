import XCTest

/// Shared launch and query helpers for the Max UI tests (task 91, slice 2).
///
/// The tests drive the real app against a real local maxd whose provider is
/// the scripted one from slice 1. The runner passes the maxd data directory
/// through the test process environment (`TEST_RUNNER_MAX_DATA_DIR` under
/// `xcodebuild`, see `apps/uitests/README.md`); the harness forwards it to
/// the app through `launchEnvironment`, which is how the app finds the
/// local device token file. No Keychain and no pairing are involved.
///
/// Without `MAX_DATA_DIR` every test skips instead of failing, so a plain
/// local `xcodebuild test` with no maxd running stays green.
@MainActor
enum E2EHarness {

    /// Accessibility identifiers of the controls the tests drive, so a
    /// lookup never depends on a localized label. Each one is set next to
    /// its control in the app; the file is in the comment.
    enum ID {
        /// Composer field (MaxKit `Composer`).
        static let composer = "chat-composer-field"
        /// Composer send button (MaxKit `Composer`).
        static let send = "composer-send"
        /// Composer mic button while idle (MaxKit `Composer`).
        static let record = "chat-composer-record"
        /// The read-only history line under the composer (MaxKit `ChatScreenParts`).
        static let offlineNotice = "chat-offline-notice"
        /// The "Waiting to send" caption under a message written offline
        /// that maxd has not seen yet (MaxKit `ChatScreen`).
        static let waitingToSend = "chat-message-waiting-to-send"
        /// Composer attach button, the `plus` menu (MaxKit `Composer`).
        static let attach = "chat-composer-attach"
        /// A picked file's chip above the composer field, its remove
        /// button and its failed state's Try again (MaxKit `Composer`).
        static let attachmentChip = "composer-attachment-tile-0"
        static let attachmentRemove = "chat-attachment-remove"
        static let attachmentRetry = "chat-attachment-retry"
        /// A message's image thumbnail and file row (MaxKit
        /// `MessageBubble`); the owner's photos are tiles above the
        /// bubble in their own container (task 903).
        static let messageImage = "chat-message-image"
        static let messagePhotoTiles = "chat-message-photo-tiles"
        static let messageFile = "chat-message-file"
        /// The full-screen image viewer and its save, share and close
        /// controls (MaxKit `MediaViewer`).
        static let mediaViewer = "chat-media-viewer"
        static let mediaSave = "chat-media-save"
        static let mediaShare = "chat-media-share"
        static let mediaClose = "chat-media-close"
        /// A message's video placeholder in its bubble, the inline
        /// player that replaces it only after a tap downloads the
        /// clip, and its expand control (MaxKit
        /// `MessageVideoAttachment`), and the full-screen player
        /// with its share and close controls (MaxKit `VideoViewer`).
        static let messageVideo = "chat-message-video"
        static let messageVideoPlayer = "chat-message-video-player"
        static let videoExpand = "chat-video-expand"
        static let videoViewer = "chat-video-viewer"
        static let videoShare = "chat-video-share"
        static let videoClose = "chat-video-close"
        /// A loaded picture in a message (MaxKit `ChatPictureView`),
        /// and the large viewer a tap on it opens
        /// (MaxKit `ChatPictureViewer`) with its close circle.
        static let messagePicture = "chat-message-picture"
        static let pictureViewer = "chat-picture-viewer"
        static let pictureClose = "chat-picture-close"
        /// The Library segment (iOS profile, Mac inspector), its
        /// Media tab and photo cells, and the detail's pinned
        /// action bar with Share and Save / Show in Finder
        /// (MaxKit `LibraryScreen`, `LibraryDetail`, task 904).
        static let profileLibrary = "profile-segment-library"
        static let inspectorLibrary = "inspector-segment-library"
        static let libraryMediaTab = "library-tab-media"
        static let libraryMediaCell = "library-media-cell"
        static let libraryDetailActions = "library-detail-actions"
        static let libraryDetailShare = "library-detail-share"
        static let libraryDetailSave = "library-detail-save-photos"
        static let libraryDetailShowFinder = "library-detail-show-finder"
        static let libraryDetailClose = "library-detail-close"
        static let libraryDetailOpenChat = "library-detail-open-chat"
        /// Replying to a message (MaxKit `ReplyChip`, `ReplyQuoteView`,
        /// `ChatScreen`): the chip and its clear button, the quote
        /// inset in the sent bubble, the menu's Reply item, and the
        /// Mac Command-R shortcut button.
        static let replyChip = "reply-chip"
        static let replyChipClear = "reply-chip-clear"
        /// The reply focus layer (task 926), its close and quote.
        static let replyFocusLayer = "reply-focus-layer"
        static let replyFocusClose = "reply-focus-close"
        static let replyFocusMessage = "reply-focus-message"
        static let replyQuote = "chat-reply-quote"
        static let messageReply = "chat-message-reply"
        static let replyShortcut = "chat-reply-shortcut"
        /// Approval card in the chat (MaxKit `ApprovalCard`).
        static let approvalCardTitle = "approval-card-title"
        static let approvalCardAllow = "approval-card-allow"
        /// The card's run grant (task 392), only where the engine offered it.
        static let approvalCardAllowRun = "approval-card-allow-run"
        static let approvalCardDeny = "approval-card-deny"
        /// The full-text sheet and its controls (MaxKit `ApprovalFullTextSheet`).
        static let approvalFullTextOpen = "approval-full-text-open"
        static let approvalFullTextSheet = "approval-full-text-sheet"
        static let approvalFullTextScroll = "approval-full-text-scroll"
        static let approvalFullTextAllow = "approval-full-text-allow"
        static let approvalFullTextClose = "approval-full-text-close"
        static let approvalRowDeny = "approval-row-deny"
        /// The menu bar panel's status line, by the state token it carries
        /// (Mac `MaxMenuBar`).
        static func menuBarStatus(_ state: String) -> String { "menu-bar-status-\(state)" }
        /// The report row only the open menu bar panel holds (Mac `MaxMenuBar`).
        static let menuBarReportProblem = "menu-bar-report-problem"
        /// Activity page ellipsis refresh, empty state and rows
        /// (Mac `MacActivityPage`, MaxKit `ActivityScreen`).
        static let activityRefresh = "activity-page-refresh"
        static let activityEmpty = "activity-empty"
        static let activityRow = "activity-row"
        static let activityApprovalRow = "activity-row-approval"
        /// The action of a full-area state, such as Try again (MaxKit `MaxStateView`).
        static let stateAction = "state-action"
        /// The sentence and the action of a one-line failure (MaxKit `MaxInlineError`).
        static let inlineErrorMessage = "inline-error-message"
        static let inlineErrorAction = "inline-error-action"
        /// Mac rail destination icons, by `Destination` raw value (`MacRail`).
        static func rail(_ destination: String) -> String { "rail-\(destination)" }
        /// The one Settings entry, at the foot of the Mac rail (`MacRail`).
        static let railSettings = "rail-settings"
        /// The floating inspector toggle at the chat column's trailing edge
        /// while the inspector is closed (`MacFloatingPill`).
        static let showInspector = "inspector-show"
        /// The same toggle while the inspector is open (`MacFloatingPill`).
        static let hideInspector = "inspector-hide"
        /// Mac inspector Approvals segment (`MacInspector`).
        static let inspectorApprovals = "inspector-segment-approvals"
        /// Mac Approvals inspector: a pending row and its Allow (`ApprovalsInspector`).
        static let approvalRowSummary = "approval-row-summary"
        static let approvalRowAllow = "approval-row-allow"
        static let approvalRowAllowRun = "approval-row-allow-run"
        /// iOS chrome: the drawer button and the profile opener (`ScreenChrome`).
        static let openMenu = "chrome-open-menu"
        static let openProfile = "chrome-context"
        /// On the chat screen the context circle is a menu; this is its profile item.
        static let openProfileMenuItem = "chrome-context-open-profile"
        /// iOS profile: its Approvals segment and its close button.
        static let profileApprovals = "profile-segment-approvals"
        static let closeProfile = "profile-close"
        /// iOS drawer: new chat, settings and the destination rows (`DrawerView`).
        static let newChat = "drawer-new-chat"
        static let openSettings = "drawer-open-settings"
        static func drawerTab(_ destination: String) -> String { "drawer-tab-\(destination)" }
        /// Every idea row (`MacIdeasScreen`, iOS `IdeasScreen`).
        static let ideaRow = "idea-row"
        /// The ask-first switch, on the Mac inspector and the iOS profile.
        static let askFirstSwitch = "ask-first-switch"
        /// Mac mascot places (`ChatMascotPlacement`): the empty
        /// chat's middle or the top centre of a chat with messages
        /// while the inspector is closed, its header while open
        /// (task 897). The rail's smaller
        /// mascot shows only off the chat, so it is absent throughout
        /// these chat tests. The inspector's connection status shows
        /// only when something is wrong, never when connected.
        static let inspectorStatus = "inspector-status"
        static let mascotChatEmpty = "mascot-chat-empty"
        static let mascotChatHeader = "mascot-chat-header"
        static let mascotInspectorHeader = "mascot-inspector-header"
        static let railAvatar = "rail-avatar"
        /// The composer rim mini-mascot (`ComposerMascotCompanion`),
        /// present only while the composer holds text (task 898).
        static let composerMascot = "composer-mascot-companion"
    }

    /// The first element anywhere in `app` with `identifier`.
    static func element(_ identifier: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any)[identifier].firstMatch
    }

    /// Waits until `element` is in the page and enabled, and says the app is
    /// not connected to maxd when it never is.
    ///
    /// iOS dims the chat controls while the engine is unreachable
    /// (`DrawerView.footer`) and does not build the chrome's context button
    /// (`ScreenChrome.chrome`), so a tap on either does nothing.
    static func requireConnected(
        _ element: XCUIElement, what: String, in app: XCUIApplication, timeout: TimeInterval = 30
    ) {
        let usable = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == true AND isEnabled == true"), object: element
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [usable], timeout: timeout), .completed,
            "the app is not connected to maxd: \(what) never became usable. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
    }

    /// The reply `apps/uitests/fixtures/chat-reply.json` scripts. Keep the
    /// two in step, or override per run with `MAX_E2E_REPLY_TEXT`.
    static let defaultReplyText = "E2E yanıtı: scripted provider çalışıyor."

    /// The outgoing message the chat tests type.
    static let outgoingText = "E2E merhaba"

    /// The maxd data directory, or a skip when the runner did not pass one.
    static func requireDataDirectory() throws -> String {
        let value = ProcessInfo.processInfo.environment["MAX_DATA_DIR"] ?? ""
        guard !value.isEmpty else {
            throw XCTSkip(
                "MAX_DATA_DIR is not set; start maxd with apps/scripts/e2e-maxd.sh "
                    + "and pass TEST_RUNNER_MAX_DATA_DIR to xcodebuild (see apps/uitests/README.md)."
            )
        }
        return value
    }

    /// The test maxd's loopback URL: port 8770, or `MAX_PORT` when the runner
    /// moved its maxd beside a running one (`TEST_RUNNER_MAX_PORT`).
    nonisolated static var engineURL: URL {
        let port = ProcessInfo.processInfo.environment["MAX_PORT"] ?? ""
        return URL(string: "http://127.0.0.1:\(port.isEmpty ? "8770" : port)")!
    }

    /// The reply text to wait for: the runner's override, else the fixture's.
    static var expectedReplyText: String {
        let override = ProcessInfo.processInfo.environment["MAX_E2E_REPLY_TEXT"] ?? ""
        return override.isEmpty ? defaultReplyText : override
    }

    /// Launches the app under test in Turkish against the given maxd.
    ///
    /// `-onboardingDismissed YES` keeps the Mac first-launch window closed;
    /// it is the same `UserDefaults` key the onboarding launcher reads.
    /// With `dark`, `-appearance dark` pins the app's own appearance mode
    /// for this launch, over whatever `AppearanceSettingsStore` has stored
    /// (an earlier run's JSON included), so the variant does not depend on
    /// the simulator or system appearance, and the launch leaves the stored
    /// settings alone. The Mac app launches without
    /// the windows of an earlier launch (`withoutWindowRestoration`), and
    /// the launch fails unless its main window is the only one.
    static func launch(dataDirectory: String, dark: Bool = false) -> XCUIApplication {
        let app = XCUIApplication()
        pointAtTestMaxd(app, dataDirectory: dataDirectory)
        app.launchArguments += [
            "-AppleLanguages", "(tr)",
            "-AppleLocale", "tr_TR",
            "-onboardingDismissed", "YES",
            // The first connection otherwise asks the owner's name in a sheet
            // that covers the drawer and Settings (`OwnerNotesSession`).
            "-ownerNotesSkipped", "YES",
        ]
        if dark {
            app.launchArguments += ["-appearance", "dark"]
        }
        #if os(macOS)
            app.launchArguments += withoutWindowRestoration
        #endif
        app.launch()
        #if os(macOS)
            assertOnlyMainWindow(in: app)
        #endif
        return app
    }

    /// Points the app at the test maxd: its data directory for the token
    /// file and, when the runner moved it, its port. The app reads
    /// `MAX_DATA_DIR` and `MAX_PORT` only in test mode, like maxd, so both
    /// variables go together with `MAX_TEST_MODE=1`.
    static func pointAtTestMaxd(_ app: XCUIApplication, dataDirectory: String) {
        app.launchEnvironment["MAX_DATA_DIR"] = dataDirectory
        app.launchEnvironment["MAX_TEST_MODE"] = "1"
        let port = ProcessInfo.processInfo.environment["MAX_PORT"] ?? ""
        if !port.isEmpty {
            app.launchEnvironment["MAX_PORT"] = port
        }
    }

    /// Clicks on macOS, taps on iOS: the one interaction that differs.
    ///
    /// On macOS 26 XCUITest reports the SwiftUI composer field and send
    /// button as not hittable even inside the window (CI run 48966734928:
    /// field (307, 662, 622, 18) in window (0, 31, 1024, 674)). `click()`
    /// then logs "Falling back to element center point" and clicks the
    /// element's centre itself; this harness adds nothing to that. The
    /// click is real: the typed text lands in the field and the send
    /// reaches maxd. An element outside the window or the screen still
    /// fails the click, as the recover and stopped tests did there.
    static func activate(_ element: XCUIElement) {
        #if os(macOS)
            element.click()
        #else
            element.tap()
        #endif
    }

    #if os(macOS)
        /// Clicks a Mac rail destination by its `Destination` raw value,
        /// such as "ideas": each icon is a plain button (`MacRail`).
        static func openRailDestination(_ destination: String, in app: XCUIApplication) {
            let row = app.buttons[ID.rail(destination)].firstMatch
            XCTAssertTrue(
                row.waitForExistence(timeout: 10),
                "rail icon '\(destination)' not found. Accessibility tree:\n\(app.debugDescription)"
            )
            activate(row)
        }

        /// Opens the settings card from the Settings icon at the foot of
        /// the rail (`MacRail`), the app's one entry point beside the app
        /// menu's Settings item.
        static func openSettings(in app: XCUIApplication) throws {
            let row = element(ID.railSettings, in: app)
            try check(
                row.waitForExistence(timeout: 10),
                "no Settings icon at the foot of the rail. Accessibility tree:\n"
                    + app.debugDescription
            )
            activate(row)
        }
    #endif

    /// Starts a new chat, so a test never lands in the chat an earlier test
    /// left behind (the app reopens the newest chat with messages).
    static func startNewChat(in app: XCUIApplication) {
        #if os(macOS)
            app.typeKey("n", modifierFlags: .command)
        #else
            openDrawer(in: app)
            let newChat = app.buttons[ID.newChat].firstMatch
            XCTAssertTrue(
                newChat.waitForExistence(timeout: 10),
                "no new chat button. Accessibility tree:\n\(app.debugDescription)"
            )
            // While the engine is unreachable the button is there and dimmed.
            requireConnected(newChat, what: "the drawer's new chat button (\(ID.newChat))", in: app)
            activate(newChat)
        #endif
    }

    /// Turns on "Ask before risky actions" in a new chat through its
    /// switch, as the owner would: the iOS profile's Approvals segment, or
    /// the Mac's Approvals inspector. A new chat has no conversation until
    /// this tap or the first send creates one, so an API-made empty chat
    /// would never open (task 133). Waits until maxd has the mode.
    static func turnOnAskFirst(in app: XCUIApplication) {
        startNewChat(in: app)
        #if os(macOS)
            let opener = app.buttons[ID.showInspector].firstMatch
            let segment = app.buttons[ID.inspectorApprovals].firstMatch
            XCTAssertTrue(opener.waitForExistence(timeout: 20), "no way to the approvals switch")
        #else
            let opener = app.buttons[ID.openProfile].firstMatch
            let segment = app.buttons[ID.profileApprovals].firstMatch
            // The chrome builds its context button only while connected.
            requireConnected(
                opener,
                what: "the profile opener (\(ID.openProfile))",
                in: app,
                timeout: 20
            )
        #endif
        activate(opener)
        #if os(iOS)
            // On a chat the circle opens a menu (share, profile) instead of the profile.
            let profileItem = app.buttons[ID.openProfileMenuItem].firstMatch
            if profileItem.waitForExistence(timeout: 3) {
                activate(profileItem)
            }
        #endif
        XCTAssertTrue(segment.waitForExistence(timeout: 10), "no Approvals segment")
        activate(segment)
        let toggle = element(ID.askFirstSwitch, in: app)
        XCTAssertTrue(
            toggle.waitForExistence(timeout: 10),
            "no ask-first switch. Accessibility tree:\n\(app.debugDescription)"
        )
        let enabled = NSPredicate(format: "isEnabled == true")
        let ready = XCTNSPredicateExpectation(predicate: enabled, object: toggle)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 20), .completed, "switch stayed disabled")
        activate(toggle)
        let on = NSPredicate { element, _ in
            let value = (element as? XCUIElement)?.value
            return (value as? String) == "1" || (value as? NSNumber)?.intValue == 1
        }
        let switched = XCTNSPredicateExpectation(predicate: on, object: toggle)
        XCTAssertEqual(
            XCTWaiter.wait(for: [switched], timeout: 15), .completed,
            "ask-first switch did not turn on. Accessibility tree:\n\(app.debugDescription)"
        )
        #if os(iOS)
            activate(app.buttons[ID.closeProfile].firstMatch)
        #endif
    }

    /// The composer field. A vertical-axis `TextField` surfaces as a text
    /// field or a text view depending on platform, so match either.
    static func composer(in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(
            format: "identifier == %@ AND (elementType == %d OR elementType == %d)",
            ID.composer,
            Int(XCUIElement.ElementType.textField.rawValue),
            Int(XCUIElement.ElementType.textView.rawValue)
        )
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// The text typed into the composer. An empty iOS text field reports
    /// its placeholder as its value (CI run of the recover test on the
    /// iOS Simulator), so a value equal to the placeholder, or to the
    /// field's own label, which is its placeholder text, reads as empty.
    static func composerText(in app: XCUIApplication) -> String {
        let field = composer(in: app)
        let value = field.value as? String ?? ""
        return value == field.placeholderValue || value == field.label ? "" : value
    }

    /// The first element whose accessibility label contains `text`.
    ///
    /// Message bubbles label themselves with their text (assistant bubbles
    /// verbatim), and activity rows label themselves with a sentence that
    /// contains their detail, so a contains-match is the robust query.
    static func element(containingLabel text: String, in app: XCUIApplication) -> XCUIElement {
        let predicate = NSPredicate(format: "label CONTAINS %@", text)
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// The first non-button element whose accessibility label (or, for a
    /// static text, value) contains `text`.
    ///
    /// Sidebar and menu rows are buttons that preview a chat's last reply, so
    /// a chat from an earlier test in the same phase would otherwise satisfy a
    /// lookup meant for the open transcript.
    static func transcriptElement(containingLabel text: String, in app: XCUIApplication) -> XCUIElement {
        // The Mac exposes a card's text as a static text's value and iOS as
        // the label. Only static texts are matched by value: other elements
        // can carry a number there.
        let predicate = NSPredicate(
            format: "(label CONTAINS %@ OR (elementType == %d AND value CONTAINS %@)) AND elementType != %d",
            text, XCUIElement.ElementType.staticText.rawValue, text, XCUIElement.ElementType.button.rawValue
        )
        return app.descendants(matching: .any).matching(predicate).firstMatch
    }

    /// The cached-history line under the composer.
    static func notReachableElement(in app: XCUIApplication) -> XCUIElement {
        element(ID.offlineNotice, in: app)
    }

    #if os(iOS)
        /// Opens the drawer from the chrome's menu button.
        static func openDrawer(in app: XCUIApplication) {
            let menu = app.buttons[ID.openMenu].firstMatch
            XCTAssertTrue(menu.waitForExistence(timeout: 20), "no menu button")
            activate(menu)
        }

        /// Opens Settings from the drawer's settings button.
        static func openSettingsFromDrawer(in app: XCUIApplication) throws {
            openDrawer(in: app)
            let settings = app.buttons[ID.openSettings].firstMatch
            try check(
                settings.waitForExistence(timeout: 10),
                "the drawer has no settings button. Accessibility tree:\n\(app.debugDescription)"
            )
            activate(settings)
        }
    #endif
}
