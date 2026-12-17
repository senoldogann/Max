import AppKit
import Foundation
import MaxKit
import Observation
import ScreenCaptureKit
import SwiftUI
import os

private let reportLogger = Logger(subsystem: "dev.senoldogan.max", category: "Reports")

/// What the root knows at the moment a problem report opens: the
/// connection in the report's terms and where the owner was. The root
/// keeps the center's copy current; opening a report snapshots it, so
/// the report describes the moment that made the owner reach for the
/// Help menu. The client it leaves with is not part of it: that is
/// read at Send from the center's `ReportDelivery`.
struct MacReportContext {
    let root: ReportRootConnection
    let chat: ChatConnectionState?
    let screen: String
    let conversationID: String?
}

/// One opening of the report window: the screenshot captured before
/// it opened and whether it starts included.
struct MacReportPresentation: Identifiable {
    let id: UUID
    let screenshotJPEG: Data?
    let includeScreenshotInitially: Bool
    let context: MacReportContext
}

/// Why a report could not even be queued.
enum MacReportError: LocalizedError {
    /// The system gave the app no Application Support directory, so
    /// there is nowhere for the outbox to keep the report.
    case noOutbox

    var errorDescription: String? {
        switch self {
        case .noOutbox:
            return String(localized: "Reports cannot be saved on this Mac right now.")
        }
    }
}

/// Problem reports on the Mac: the one outbox, the report window's
/// presentation, and the counts Settings shows.
///
/// The app owns the center and hands it to the root, Settings and
/// the menu bar; the outbox itself is one per app, in Max's own
/// Application Support folder through `ReportOutbox.inApplicationSupport()`.
@MainActor
@Observable
final class MacReportCenter {
    /// The report window's id, shared by every entry point.
    static let windowID = "report"

    private static let sharedOutbox = ReportOutbox.inApplicationSupport()
    private static let sharedDelivery = sharedOutbox.map { ReportDelivery(outbox: $0) }

    /// The report window's current opening, keyed by its
    /// presentation so reopening the window never replaces the
    /// owner's half-written note.
    private(set) var presentation: MacReportPresentation?

    /// The outbox counts and entries Settings lists, refreshed when
    /// Settings appears and after every send or flush.
    private(set) var counts = ReportOutboxCounts(waiting: 0, failed: 0)
    private(set) var entries: [ReportOutboxEntrySummary] = []

    private let outbox: ReportOutbox?
    private let delivery: ReportDelivery?
    private var reportMetricsSupported = false
    /// The root's latest context, snapshotted when a report opens.
    /// Before the root first connects, a report is `unavailable` and
    /// simply queues.
    private var latestContext = MacReportContext(
        root: .unavailable, chat: nil,
        screen: Destination.chat.rawValue, conversationID: nil
    )

    init() {
        outbox = Self.sharedOutbox
        delivery = Self.sharedDelivery
    }

    /// The root's connection or visible screen moved: keep the
    /// snapshot a report would take current.
    func updateContext(_ context: MacReportContext) {
        latestContext = context
    }

    /// Prepares one opening of the report window, capturing the main
    /// Max window before the report window covers it. A second
    /// opening while the window is already up keeps the first
    /// presentation, note and all; the caller still brings the
    /// window forward. The screenshot starts excluded while a live
    /// browser or desktop view is on screen, included otherwise.
    func preparePresentation() async {
        guard presentation == nil else { return }
        let screenshotJPEG = await Self.mainWindowJPEG()
        // Two quick openings both capture; the first one to finish wins.
        guard presentation == nil else { return }
        presentation = MacReportPresentation(
            id: UUID(),
            screenshotJPEG: screenshotJPEG,
            includeScreenshotInitially: screenshotJPEG != nil
                && !LiveViewVisibility.shared.isVisible,
            context: latestContext
        )
    }

    /// The report window closed: the next opening starts fresh.
    func presentationClosed() {
        presentation = nil
    }

    /// The root found the connection usable: on launch once the
    /// version check passes, and again whenever it becomes usable after
    /// being offline or unavailable. Reports sent from now on leave with
    /// this client.
    func connectionUsable(client: MaxClient, reportMetricsSupported: Bool = false) {
        self.reportMetricsSupported = reportMetricsSupported
        delivery?.connectionUsable(client: client)
    }

    /// The root is no longer ready: reports sent from now on queue
    /// until the connection is usable again.
    func connectionLost() {
        reportMetricsSupported = false
        delivery?.connectionLost()
    }

    /// Tries the queued reports with the usable connection's client and
    /// rereads the counts. The root runs it after `connectionUsable`;
    /// once the connection is lost again it sends nothing.
    func flushQueued() async {
        guard let delivery else { return }
        await delivery.flushQueued(now: .now)
        await refresh()
    }

    /// Rereads the counts and entries from disk for Settings.
    func refresh() async {
        guard let outbox else { return }
        counts = await outbox.counts()
        entries = await outbox.entries()
    }

    /// Builds the report from the window's note and screenshot and
    /// queues it in the outbox, delivering at once when the connection
    /// is usable at this moment, wherever it stood when the window
    /// opened. A queued report is a success: the
    /// window closes and the outbox retries on its own.
    func send(
        note: String, screenshotJPEG: Data?,
        presentation: MacReportPresentation
    ) async throws {
        guard let delivery else { throw MacReportError.noOutbox }
        let context = presentation.context
        let metrics = reportMetricsSupported ? await MetricKitCollector.shared.metrics() : nil
        let report = try ProblemReport(
            id: UUID(),
            createdAt: .now,
            note: note,
            platform: .macos,
            appVersion: Self.bundleValue("CFBundleShortVersionString"),
            appBuild: Self.bundleValue("CFBundleVersion"),
            osVersion: String(
                ProcessInfo.processInfo.operatingSystemVersionString.prefix(64)
            ),
            deviceModel: Self.deviceModel,
            apiVersion: ClientVersion.current.apiVersion,
            connection: reportConnection(root: context.root, chat: context.chat),
            screen: context.screen,
            conversationID: context.conversationID,
            events: await DiagnosticsLog.shared.events(),
            previousSessionEvents: await DiagnosticsLog.shared.previousSessionEvents,
            screenshotJPEG: screenshotJPEG, appMetrics: metrics
        ).strippedUnlessReportMetrics(reportMetricsSupported)
        _ = try await delivery.send(report, now: .now)
        await refresh()
    }

    /// One Info.plist version field, inside the report's 1–64 limit
    /// even when the bundle does not carry it.
    private static func bundleValue(_ key: String) -> String {
        let value = Bundle.main.object(forInfoDictionaryKey: key) as? String ?? ""
        return value.isEmpty ? "0" : String(value.prefix(64))
    }

    /// The hardware model identifier, for example "Mac16,8", from
    /// `hw.model`; "unknown" when the system will not say.
    private static var deviceModel: String {
        var size = 0
        guard sysctlbyname("hw.model", nil, &size, nil, 0) == 0, size > 1 else {
            return "unknown"
        }
        var buffer = [CChar](repeating: 0, count: size)
        guard sysctlbyname("hw.model", &buffer, &size, nil, 0) == 0 else {
            return "unknown"
        }
        let bytes = buffer.prefix { $0 != 0 }.map { UInt8(bitPattern: $0) }
        let model = String(decoding: bytes, as: UTF8.self)
        return model.isEmpty ? "unknown" : String(model.prefix(64))
    }

    /// The main Max window as a JPEG at 0.7 quality, captured before
    /// the report window opens. The main window is preferred over
    /// whichever window is key, so opening from the menu bar or
    /// Settings still captures Max itself; the report window is never
    /// captured. ScreenCaptureKit's current-process content lets an
    /// app capture its own windows without Screen Recording consent,
    /// so this never asks for it; `cacheDisplay` is not used because
    /// it draws only AppKit views and leaves SwiftUI's layers blank.
    /// A failed capture, or one over the report's 4 MiB screenshot
    /// limit, is left out rather than failing the report.
    private static func mainWindowJPEG() async -> Data? {
        guard let window = NSApp.windows.first(where: {
            $0.identifier?.rawValue.hasPrefix("main") == true && $0.isVisible
        }) else {
            return nil
        }
        do {
            let content = try await SCShareableContent.currentProcess
            guard let target = content.windows.first(where: {
                $0.windowID == CGWindowID(window.windowNumber)
            }) else {
                reportLogger.error("report_capture_failed reason=window_not_shareable")
                return nil
            }
            let configuration = SCStreamConfiguration()
            configuration.width = Int(target.frame.width * window.backingScaleFactor)
            configuration.height = Int(target.frame.height * window.backingScaleFactor)
            configuration.showsCursor = false
            let image = try await SCScreenshotManager.captureImage(
                contentFilter: SCContentFilter(desktopIndependentWindow: target),
                configuration: configuration
            )
            guard let jpeg = NSBitmapImageRep(cgImage: image).representation(
                using: .jpeg, properties: [.compressionFactor: 0.7]
            ), jpeg.count <= 4 * 1024 * 1024 else {
                return nil
            }
            return jpeg
        } catch {
            reportLogger.error(
                "report_capture_failed error=\(String(describing: error), privacy: .public)"
            )
            return nil
        }
    }
}

/// The report window's content: the shared report sheet for the
/// current presentation. The window's title bar carries the title and
/// the close button, so the sheet needs no header. Send queues through
/// the center and closes the window when that returns; a failed save
/// throws first and the window stays open with the note.
struct MacReportWindowView: View {
    let center: MacReportCenter
    @Environment(\.dismissWindow) private var dismissWindow

    var body: some View {
        Group {
            if let presentation = center.presentation {
                ReportSheet(
                    screenshotJPEG: presentation.screenshotJPEG,
                    includeScreenshotInitially: presentation.includeScreenshotInitially,
                    onSend: { note, screenshot in
                        try await center.send(
                            note: note, screenshotJPEG: screenshot,
                            presentation: presentation
                        )
                        dismissWindow(id: MacReportCenter.windowID)
                    }
                )
                .id(presentation.id)
            } else {
                // The window was restored without an opening (for
                // example after a relaunch): prepare one now. The
                // capture still takes the main window, never this one.
                Color.clear
                    .frame(minWidth: 320, minHeight: 420)
                    .task { await center.preparePresentation() }
            }
        }
        // The title bar ends where the sheet begins: give the note the
        // same margin below it as at the window's sides.
        .contentMargins(.top, MaxTheme.Spacing.screenMargin, for: .scrollContent)
        .onDisappear { center.presentationClosed() }
    }
}

extension OpenWindowAction {
    /// Opens the report window with a fresh capture of the main
    /// window, or brings the open one forward with its note intact.
    /// Every entry point goes through here: the Help menu, the menu
    /// bar and Settings.
    @MainActor
    func openReport(center: MacReportCenter) {
        Task {
            await center.preparePresentation()
            self(id: MacReportCenter.windowID)
            NSApp.activate()
        }
    }
}
