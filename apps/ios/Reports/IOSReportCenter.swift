import Foundation
import MaxKit
import Observation
import SwiftUI
import UIKit

/// What the root knows at the moment a problem report opens: the
/// connection in the report's terms, the client a send may use right
/// now, and where the owner was. Captured when the sheet opens, not
/// when Send is tapped, so the report describes the moment that made
/// the owner shake the phone.
struct IOSReportContext {
    let root: ReportRootConnection
    let chat: ChatConnectionState?
    /// The client to deliver with, or nil while there is no usable
    /// connection; the report then waits in the outbox.
    let client: MaxClient?
    /// Whether this build's API version matches the engine's, as far
    /// as the root knows; flushing holds while they differ.
    let versionsMatch: Bool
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

    /// Whether a shake opens the report sheet. On by default; the
    /// Settings toggle writes it through to UserDefaults.
    var shakeEnabled: Bool {
        didSet { defaults.set(shakeEnabled, forKey: Self.shakeEnabledKey) }
    }

    /// The report sheet while it is up, keyed by its presentation so
    /// a second shake never reopens it over the owner's note.
    var presentation: IOSReportPresentation?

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
    private let defaults: UserDefaults

    init(defaults: UserDefaults) {
        self.defaults = defaults
        outbox = Self.sharedOutbox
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

    /// Flushes the outbox with a client the root just found usable:
    /// on launch once the probe passes, and again whenever the
    /// connection becomes usable after being offline or unavailable.
    func flush(client: MaxClient) async {
        guard let outbox else { return }
        _ = await outbox.flush(client: client, versionsMatch: true, now: .now)
        await refresh()
    }

    /// Rereads the counts and entries from disk for Settings.
    func refresh() async {
        guard let outbox else { return }
        counts = await outbox.counts()
        entries = await outbox.entries()
    }

    /// Builds the report from the sheet's note and screenshot and
    /// queues it in the outbox, delivering at once when the context
    /// holds a usable client. A queued report is a success: the
    /// sheet dismisses and the outbox retries on its own.
    func send(
        note: String, screenshotJPEG: Data?,
        presentation: IOSReportPresentation
    ) async throws {
        guard let outbox else { throw IOSReportError.noOutbox }
        let context = presentation.context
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
            screenshotJPEG: screenshotJPEG
        )
        _ = try await outbox.send(
            report, client: context.client,
            versionsMatch: context.versionsMatch, now: .now
        )
        await refresh()
    }

    /// One Info.plist version field, inside the report's 1–64 limit
    /// even when the bundle does not carry it.
    private static func bundleValue(_ key: String) -> String {
        let value = Bundle.main.object(forInfoDictionaryKey: key) as? String ?? ""
        return value.isEmpty ? "0" : String(value.prefix(64))
    }

    /// The hardware model identifier, for example "iPhone17,1".
    private static var deviceModel: String {
        var system = utsname()
        uname(&system)
        let model = withUnsafePointer(to: &system.machine) {
            $0.withMemoryRebound(to: CChar.self, capacity: 1) {
                String(cString: $0)
            }
        }
        return model.isEmpty ? "unknown" : String(model.prefix(64))
    }
}
