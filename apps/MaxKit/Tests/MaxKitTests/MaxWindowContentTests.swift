#if os(macOS)
    import AppKit
    import SwiftUI
    import XCTest
    @testable import MaxKit

    /// The minimum height a window takes from its content.
    ///
    /// Found by the Mac UI tests `testOfflineLiveRecoversWhenMaxdRestarts` and
    /// `testStoppedScreenTryAgainRecoversWhenMaxdStarts` on CI run 48966734928
    /// (PR #253): after the offline line or the "Max is not running" screen
    /// had been shown, the main window was 966 and 984 pt tall on a screen
    /// whose visible frame is 677 pt, and the composer could not be clicked.
    /// A window's minimum size is what its content reports for a zero
    /// proposal (`NSHostingController.sizingOptions` `.minSize`).
    @MainActor
    final class MaxWindowContentTests: XCTestCase {

        /// The visible height of the CI runner's screen (1024 × 768).
        private let smallScreenHeight: CGFloat = 677

        func testTheNotRunningScreenAsksForMoreThanTheScreenOnItsOwn() {
            XCTAssertGreaterThan(minimumHeight(of: notRunning), smallScreenHeight)
        }

        func testTheOfflineLineAsksForMoreThanTheScreenOnItsOwn() {
            XCTAssertGreaterThan(minimumHeight(of: offlineLine), smallScreenHeight)
        }

        func testWindowContentKeepsTheNotRunningScreenToItsMinimum() {
            XCTAssertEqual(minimumHeight(of: notRunning.windowContent()), 480)
        }

        func testWindowContentKeepsTheOfflineLineToItsMinimum() {
            XCTAssertEqual(minimumHeight(of: offlineLine.windowContent()), 480)
        }

        func testWindowContentFillsTheWindow() {
            let size = NSHostingController(rootView: notRunning.windowContent())
                .sizeThatFits(in: CGSize(width: 900, height: 600))
            XCTAssertEqual(size.height, 600)
        }

        private var notRunning: some View {
            MaxStateView(
                icon: .plug, title: "Max is not running", failure: LocalEngineProblem.notAnswering.text,
                action: MaxStateAction(title: "Try again", isRunning: false, perform: {})
            )
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }

        private var offlineLine: some View {
            VStack {
                Spacer(minLength: 0)
                ChatOfflineRow(savedText: "now", isRetrying: false, onRetry: {})
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }

        private func minimumHeight(of view: some View) -> CGFloat {
            NSHostingController(rootView: view).sizeThatFits(in: .zero).height
        }
    }

    extension View {
        fileprivate func windowContent() -> some View {
            MaxWindowContent(minHeight: 480) { self }
        }
    }
#endif
