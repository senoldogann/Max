#if os(macOS)
    import AppKit
    import SwiftUI
    import XCTest
    @testable import MaxKit

    /// The minimum height a window takes from its content: the size the
    /// content reports for a zero proposal (`NSHostingController`
    /// `sizingOptions` `.minSize`).
    ///
    /// Found by the Mac UI tests `testOfflineLiveRecoversWhenMaxdRestarts` and
    /// `testStoppedScreenTryAgainRecoversWhenMaxdStarts` on CI run 48966734928
    /// (PR #253): after the offline line or the "Max is not running" screen
    /// had been shown, the main window was 966 and 984 pt tall on a 768 pt
    /// screen, and the composer could not be clicked. No assertion here
    /// depends on the machine's fonts or screen.
    @MainActor
    final class MaxWindowContentTests: XCTestCase {

        private let floor: CGFloat = 480

        /// The mechanism, on content this test controls: a long wrapping
        /// text with a fixed vertical size asks, at the zero width a window
        /// measures its minimum at, for many times the height it needs at a
        /// real width.
        func testAFixedSizeWrappingTextAsksForFarMoreAtZeroWidth() {
            let atZero = size(of: longText, in: .zero).height
            let atRealWidth = size(of: longText, in: CGSize(width: 600, height: 0)).height
            XCTAssertGreaterThan(atZero, 10 * atRealWidth)
        }

        func testWindowContentKeepsALongWrappingTextToTheFloor() {
            XCTAssertEqual(size(of: longText.windowContent(floor), in: .zero).height, floor)
        }

        func testWindowContentKeepsTheNotRunningScreenToTheFloor() {
            let wrapped = size(of: notRunning.windowContent(floor), in: .zero).height
            XCTAssertEqual(wrapped, floor)
            XCTAssertGreaterThan(size(of: notRunning, in: .zero).height, wrapped)
        }

        func testWindowContentKeepsTheOfflineLineToTheFloor() {
            let wrapped = size(of: offlineLine.windowContent(floor), in: .zero).height
            XCTAssertEqual(wrapped, floor)
            // Since the row caps its sentence at two lines (task 570), the
            // offline line alone no longer outgrows the floor at zero width;
            // before the cap it did, and pushed the composer below the window.
            XCTAssertLessThanOrEqual(size(of: offlineLine, in: .zero).height, wrapped)
        }

        /// The offline row itself, measured at zero width, stays the height
        /// it has in the window: its sentence is capped at the two lines it
        /// takes at the column's width, so it cannot wrap a word per line
        /// into the detail column's minimum height. Found by the Mac UI
        /// tests on CI run 49242818033 (PR #432): patch 771 capped the
        /// window content's own report and the frames did not move, so the
        /// inflated minimum height reaches the split view through the bar's
        /// children, not through that report.
        func testOfflineRowKeepsItsHeightAtZeroWidth() {
            let row = ChatOfflineRow(
                notice: "Max is not reachable. You are reading the history saved now.",
                isRetrying: false,
                onRetry: {}
            )
            XCTAssertLessThanOrEqual(size(of: row, in: .zero).height, 64)
        }

        /// The empty composer with the long offline placeholder, measured
        /// at zero width, stays one line tall for the same reason: the
        /// placeholder is one line while the draft is empty, so it cannot
        /// wrap into the field's five lines in a minimum-size measurement
        /// (CI run 49242818033, PR #432). One line on the Mac is the floating
        /// pill's 64 pt token (`docs/mac-design.md`).
        func testEmptyComposerKeepsItsHeightAtZeroWidth() {
            let composer = Composer(
                text: .constant(""),
                placeholder: localized("Offline. Sends when Max is back.", table: "Chat"),
                onSend: {}, onMic: {}, onStop: nil, dictation: .idle, coveredByDrawer: false
            )
            XCTAssertLessThanOrEqual(size(of: composer, in: .zero).height, MaxTheme.Spacing.composerHeight)
        }

        func testWindowContentFillsTheWindow() {
            XCTAssertEqual(size(of: notRunning.windowContent(floor), in: CGSize(width: 900, height: 600)).height, 600)
        }

        /// An infinite proposal (the window's maximum size) gets what the
        /// content reports.
        func testWindowContentLeavesTheMaximumSizeToTheContent() {
            let infinite = CGSize(width: CGFloat.infinity, height: CGFloat.infinity)
            XCTAssertEqual(size(of: bounded.windowContent(floor), in: infinite), CGSize(width: 700, height: 500))
            XCTAssertEqual(size(of: bounded, in: infinite), CGSize(width: 700, height: 500))
        }

        /// A zero width with no height asked for is the same minimum
        /// measurement as the zero proposal, so it gets the floor too, not
        /// the height the content fitted wrapped at zero width. Found by
        /// the Mac UI tests `testOfflineHistoryStaysWritable` and
        /// `testOfflineLiveNoticesKilledMaxd` on CI run 49207931776
        /// (PR #432): the window stayed 674 pt tall, its content laid out
        /// about 180 pt taller, and the offline composer field sat at
        /// y 842, below the window, so it could not be clicked.
        func testWindowContentKeepsAZeroWidthMeasurementToTheFloor() {
            let fitted = CGSize(width: 700, height: 854)
            let reported = MaxWindowContent.reportedSize(
                proposal: ProposedViewSize(width: 0, height: nil), fitted: fitted, minHeight: floor
            )
            XCTAssertEqual(reported, CGSize(width: 700, height: floor))
        }

        /// The other proposals keep their answers: a finite height fills
        /// it, the ideal and maximum proposals keep the fitted size.
        func testWindowContentReportedSizeForTheOtherProposals() {
            let fitted = CGSize(width: 700, height: 854)
            XCTAssertEqual(
                MaxWindowContent.reportedSize(
                    proposal: ProposedViewSize(width: 1024, height: 674), fitted: fitted, minHeight: floor
                ),
                CGSize(width: 700, height: 674)
            )
            XCTAssertEqual(
                MaxWindowContent.reportedSize(
                    proposal: ProposedViewSize(width: nil, height: nil), fitted: fitted, minHeight: floor
                ),
                fitted
            )
            XCTAssertEqual(
                MaxWindowContent.reportedSize(
                    proposal: ProposedViewSize(width: .infinity, height: .infinity),
                    fitted: fitted, minHeight: floor
                ),
                fitted
            )
        }

        /// An unspecified proposal (the window's ideal size) gets what the
        /// content reports.
        func testWindowContentLeavesTheIdealSizeToTheContent() {
            let ideal = NSHostingController(rootView: bounded.windowContent(floor)).view.fittingSize
            XCTAssertEqual(ideal, CGSize(width: 300, height: 200))
            XCTAssertEqual(NSHostingController(rootView: bounded).view.fittingSize, ideal)
        }

        private var longText: some View {
            Text(String(repeating: "Max keeps this window on the screen. ", count: 60))
                .fixedSize(horizontal: false, vertical: true)
        }

        /// Content with known minimum, ideal and maximum sizes.
        private var bounded: some View {
            Color.clear.frame(
                minWidth: 100, idealWidth: 300, maxWidth: 700,
                minHeight: 50, idealHeight: 200, maxHeight: 500
            )
        }

        private var notRunning: some View {
            MaxStateView(
                icon: .plug, title: "Max is not running", failure: LocalEngineProblem.notAnswering.text,
                action: MaxStateAction(title: "Try again", isRunning: false, perform: {})
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }

        /// The real line the offline chat shows, worded by the same function
        /// the screen uses, so its length is the owner's, not the test's.
        private var offlineLine: some View {
            VStack {
                Spacer(minLength: 0)
                ChatOfflineRow(
                    notice: chatOfflineNotice(
                        cause: .macAsleep(lastSeenAt: noticeDate),
                        savedAt: noticeDate,
                        now: noticeDate,
                        calendar: Calendar(identifier: .gregorian),
                        locale: Locale(identifier: "en")
                    ),
                    isRetrying: false,
                    onRetry: {}
                )
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }

        private var noticeDate: Date {
            Date(timeIntervalSince1970: 1_800_000_000)
        }

        private func size(of view: some View, in proposal: CGSize) -> CGSize {
            NSHostingController(rootView: view).sizeThatFits(in: proposal)
        }
    }

    extension View {
        fileprivate func windowContent(_ minHeight: CGFloat) -> some View {
            MaxWindowContent(minHeight: minHeight) { self }
        }
    }
#endif
