import Foundation
import MaxKit
import Observation

/// The welcome window's state, shared with Settings → Setup and Dictation:
/// the grants maxd reports and the dictation model.
///
/// The steps are pure (`onboardingSteps`); this type reads them from maxd
/// through `OnboardingGrantsReader` — which owns the read order, so a
/// cancelled read keeps the last grants (task 492) — names the Automation
/// apps, and installs the model, so no window invents a row.
@MainActor
@Observable
final class OnboardingSession {
    /// The grant read: one at a time, and a cancelled read is no new read.
    let grants: OnboardingGrantsReader

    private(set) var appNames: [String: String] = [:]
    private(set) var modelState = DictationModelState.unknown
    /// The grant whose system prompt is up, so its row shows progress
    /// and no second prompt starts (task 440).
    private(set) var asking: PermissionRequestKind?

    init() {
        grants = OnboardingGrantsReader(
            makeClient: { try MacConnection.localClient() },
            failureText: localEngineErrorText(for:)
        )
    }

    /// The grants maxd last reported.
    var permissions: Permissions? { grants.permissions }

    /// Why the last read failed, or nil. A cancelled read writes none.
    var errorText: String? { grants.errorText }

    /// True while the grants are being read, for the checklist's spinner.
    var isLoading: Bool { grants.isLoading }

    /// The grant rows: none until maxd has answered.
    var steps: [OnboardingStep] {
        guard let permissions else { return [] }
        return onboardingSteps(permissions: permissions, appNames: appNames)
    }

    /// True once the grants Max needs are given, so "Done" turns on.
    var isComplete: Bool {
        permissions != nil && onboardingIsComplete(steps)
    }

    /// Reads the grants from maxd, then the Automation apps' names. A refresh
    /// asked for while one runs is not dropped: the running one reads again
    /// when it ends, so a grant given meanwhile is not lost.
    func refresh() async {
        await grants.refresh()
        updateAppNames()
        await refreshModelState()
    }

    private func updateAppNames() {
        guard let permissions = grants.permissions else { return }
        appNames = installedAppNames(bundleIDs: permissions.automation.map(\.bundleID))
    }

    /// Asks macOS for Calendar or Reminders access (task 440). The
    /// prompt is MaxAgent's, raised by the engine; the report that
    /// answers replaces the rows, so a grant or a refusal shows at once.
    func ask(_ kind: PermissionRequestKind) async {
        guard asking == nil else { return }
        asking = kind
        defer { asking = nil }
        do {
            if client == nil { client = try MacConnection.localClient() }
            guard let client else { return }
            let engine = try await client.serverInfo()
            let report = try await client.requestPermission(kind, engine: engine)
            appNames = installedAppNames(bundleIDs: report.automation.map(\.bundleID))
            permissions = report
            errorText = nil
        } catch {
            errorText = localEngineErrorText(for: error)
        }
    }

    /// Downloads the stored language's model. Progress and failure stay on the row.
    func installDictationModel() async {
        guard modelState != .downloading else { return }
        modelState = .downloading
        do {
            let locale = try dictationLocale(
                from: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
            )
            try await DictationModel.install(locale: locale)
            modelState = .installed
        } catch {
            modelState = .failed(dictationDownloadAdvice)
        }
    }

    /// Reads whether the stored language's model is on this Mac, for when
    /// the owner picks another language.
    func refreshModelState() async {
        guard modelState != .downloading else { return }
        do {
            let locale = try dictationLocale(
                from: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
            )
            let installed = await DictationModel.isInstalled(locale: locale)
            modelState = installed ? .installed : .missing
        } catch {
            modelState = .failed(dictationDownloadAdvice)
        }
    }

    /// What the owner can do when the model cannot be read or fetched; the
    /// system's own error text is not for the owner.
    private var dictationDownloadAdvice: String {
        String(localized: "Check your internet connection, then try again.")
    }
}
