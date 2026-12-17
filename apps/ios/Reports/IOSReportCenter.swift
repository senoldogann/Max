import Foundation
import MaxKit
import Observation
import SwiftUI
import UIKit

/// What the root knows at the moment a problem report opens: the
/// connection in the report's terms and where the owner was. Captured
/// when the sheet opens, not when Send is tapped, so the report
/// describes the moment that made the owner shake the phone. The
/// client it leaves with is not part of it: that is read at Send from
/// the center's `ReportDelivery`.
struct IOSReportContext {
    let root: ReportRootConnection
    let chat: ChatConnectionState?
    let screen: String
    let conversationID: String?
}

/// One opening of the report sheet: the screenshot captured before it
/// opened and whether it starts included.
struct IOSReportPresentation: Identifiable {
    let id = UUID()
    let screenshotJPEG: Data?
    let includeScreenshotInitially: Bool
    let context: IOSReportContext
}

/// Why a report could not even be queued.
enum IOSReportError: LocalizedError {
    /// The system gave the app no Application Support directory, so
    /// there is nowhere for the outbox to keep the report.
    case noOutbox

    var errorDescription: String? {
        switch self {
        case .noOutbox:
            return String(
                localized: "Reports cannot be saved on this iPhone right now."
            )
        }
    }
}

/// Problem reports on the iPhone: the one outbox, the shake setting,
/// the sheet's presentation, and the counts Settings shows.
///
/// The root owns the center and hands it to Settings; the outbox
/// itself is one per app, shared across root rebuilds after pairing
/// or unpairing, in Application Support through
/// `ReportOutbox.inApplicationSupport()`.
@MainActor
@Observable
final class IOSReportCenter {
    /// The UserDefaults key of the shake toggle, read by the window's
    /// shake handler before it captures anything.
    static let shakeEnabledKey = "shakeToReportProblem"

    private static let sharedOutbox = ReportOutbox.inApplicationSupport()
    /// One per app like the outbox, so the pairing screen's center and
    /// the root's center send with the same usable client.
    private static let sharedDelivery = sharedOutbox.map { ReportDelivery(outbox: $0) }

    /// Whether a shake opens the report sheet. On by default; the
    /// Settings toggle writes it through to UserDefaults.
    var shakeEnabled: Bool {
        didSet { defaults.set(shakeEnabled, forKey: Self.shakeEnabledKey) }
    }

    /// The report sheet while it is up, keyed by its presentation so
    /// a second shake never reopens it over the owner's note.
    var presentation: IOSReportPresentation?

    /// The confirmation toast after a send, while it is up: the
    /// sheet dismisses onto the chat, so this is the only sign the
    /// report went anywhere. It clears itself after a few seconds.
    private(set) var toast: IOSReportToast?

    /// The presentation as a sheet binding, so dismissing the sheet
    /// clears it.
    var presentationBinding: Binding<IOSReportPresentation?> {
        Binding(get: { self.presentation }, set: { self.presentation = $0 })
    }

    /// The outbox counts and entries Settings lists, refreshed when
    /// Settings appears and after every send or flush.
    private(set) var counts = ReportOutboxCounts(waiting: 0, failed: 0)
    private(set) var entries: [ReportOutboxEntrySummary] = []

    private let outbox: ReportOutbox?
    private let delivery: ReportDelivery?
    private let defaults: UserDefaults
    private var reportMetricsSupported = false

    init(defaults: UserDefaults) {
        self.defaults = defaults
        outbox = Self.sharedOutbox
        delivery = Self.sharedDelivery
        shakeEnabled = defaults.object(forKey: Self.shakeEnabledKey) as? Bool ?? true
    }

    /// The presentation for one opening, or nil while the sheet is
    /// already up. The screenshot starts excluded while a live
    /// browser or desktop view is on screen, included otherwise.
    func makePresentation(
        screenshotJPEG: Data?, context: IOSReportContext
    ) -> IOSReportPresentation? {
        guard presentation == nil else { return nil }
        return IOSReportPresentation(
            screenshotJPEG: screenshotJPEG,
            includeScreenshotInitially: screenshotJPEG != nil
                && !LiveViewVisibility.shared.isVisible,
            context: context
        )
    }

    /// The root found the connection usable: on launch once the probe
    /// passes, and again whenever it becomes usable after being offline
    /// or unavailable. Reports sent from now on leave with this client.
    /// Not async, so a `connectionLost` that follows is never overtaken
    /// by it.
    func connectionUsable(client: MaxClient, reportMetricsSupported: Bool = false) {
        self.reportMetricsSupported = reportMetricsSupported
        delivery?.connectionUsable(client: client)
    }

    /// The root went offline, unavailable or unpaired: reports sent
    /// from now on queue until the connection is usable again.
    func connectionLost() {
        reportMetricsSupported = false
        delivery?.connectionLost()
    }

    /// Tries the queued reports with the usable connection's client and
    /// rereads the counts. The root starts it after `connectionUsable`;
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

    /// Builds the report from the sheet's note and screenshot and
    /// queues it in the outbox, delivering at once when the connection
    /// is usable at this moment, wherever it stood when the sheet
    /// opened. A queued report is a success: the sheet dismisses and
    /// the outbox retries on its own.
    func send(
        note: String, screenshotJPEG: Data?,
        presentation: IOSReportPresentation
    ) async throws {
        guard let delivery else { throw IOSReportError.noOutbox }
        let context = presentation.context
        let metrics = reportMetricsSupported ? await MetricKitCollector.shared.metrics() : nil
        let report = try ProblemReport(
            id: UUID(),
            createdAt: .now,
            note: note,
            platform: .ios,
            appVersion: Self.bundleValue("CFBundleShortVersionString"),
            appBuild: Self.bundleValue("CFBundleVersion"),
            osVersion: String(UIDevice.current.systemVersion.prefix(64)),
            deviceModel: Self.deviceModel,
            apiVersion: ClientVersion.current.apiVersion,
            connection: reportConnection(root: context.root, chat: context.chat),
            screen: context.screen,
            conversationID: context.conversationID,
            events: await DiagnosticsLog.shared.events(),
            previousSessionEvents: await DiagnosticsLog.shared.previousSessionEvents,
            screenshotJPEG: screenshotJPEG, appMetrics: metrics
        ).strippedUnlessReportMetrics(reportMetricsSupported)
        let result = try await delivery.send(report, now: .now)
        await refresh()
        showToast(for: result)
    }

    /// Puts the send's confirmation up and takes it down again
    /// after a few seconds, unless a newer send replaced it. A
    /// queued report says so: it is saved, not sent yet.
    private func showToast(for result: ReportSendResult) {
        let toast = IOSReportToast(
            id: UUID(), kind: IOSReportToast.kind(for: result)
        )
        self.toast = toast
        Task {
            try? await Task.sleep(for: .seconds(3.5))
            if self.toast?.id == toast.id {
                self.toast = nil
            }
        }
    }

    /// One Info.plist version field, inside the report's 1–64 limit
    /// even when the bundle does not carry it.
    private static func bundleValue(_ key: String) -> String {
        let value = Bundle.main.object(forInfoDictionaryKey: key) as? String ?? ""
        return value.isEmpty ? "0" : String(value.prefix(64))
    }

    /// The hardware model identifier, for example "iPhone17,1". On
    /// the Simulator the utsname machine is the host architecture,
    /// so `reportDeviceModel` prefers the simulated model there.
    private static var deviceModel: String {
        var system = utsname()
        uname(&system)
        let machine = withUnsafePointer(to: &system.machine) {
            $0.withMemoryRebound(to: CChar.self, capacity: 1) {
                String(cString: $0)
            }
        }
        return reportDeviceModel(
            simulatorModelIdentifier: ProcessInfo.processInfo
                .environment["SIMULATOR_MODEL_IDENTIFIER"],
            machine: machine
        )
    }
}
