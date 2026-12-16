import Foundation

/// The UserDefaults key that keeps the welcome window closed at launch.
/// The app never sets it; UI tests pass `-onboardingDismissed YES` so the
/// window stays out of their way.
public let onboardingDismissedKey = "onboardingDismissed"

/// Whether "Done" waits for a step. macOS lists an app under Automation
/// only after Max first scripts it, so an Automation row cannot always be
/// granted ahead of time; it is optional, as is the dictation model.
public enum OnboardingRequirement: Equatable, Sendable {
    case required
    case optional
}

/// One grant row of the welcome window and of Settings → Setup.
public struct OnboardingStep: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let detail: String
    public let status: PermissionState
    /// The System Settings pane the row opens.
    public let pane: PermissionPane
    public let requirement: OnboardingRequirement
    /// The status words and dot, and whether the row offers the System
    /// Settings button: the Esc-stop row's unavailable state has neither
    /// a grant state nor a button (task 695).
    public let statusPresentation: PermissionStatusPresentation
    public let showsSettingsButton: Bool

    public init(
        id: String, title: String, detail: String, status: PermissionState,
        pane: PermissionPane, requirement: OnboardingRequirement,
        statusPresentation: PermissionStatusPresentation, showsSettingsButton: Bool
    ) {
        self.id = id
        self.title = title
        self.detail = detail
        self.status = status
        self.pane = pane
        self.requirement = requirement
        self.statusPresentation = statusPresentation
        self.showsSettingsButton = showsSettingsButton
    }
}

/// Where the on-device dictation model stands, for the dictation row.
public enum DictationModelState: Equatable, Sendable {
    case unknown
    case installed
    case missing
    case downloading
    case failed(String)
}

/// The grant steps in order: Accessibility and Screen Recording, which
/// Max needs, then the optional Contacts, Full Disk Access, Esc to stop,
/// Calendar and Reminders rows (only their tools need them) and one optional Automation
/// row per app the engine reports.
///
/// Pure: the app passes the engine's grants and the app names it resolved.
public func onboardingSteps(
    permissions: Permissions, appNames: [String: String]
) -> [OnboardingStep] {
    permissionRows(permissions, appNames: appNames).map { row in
        OnboardingStep(
            id: row.id,
            title: row.title,
            detail: row.detail,
            status: row.status,
            pane: row.pane,
            requirement: row.pane == .accessibility || row.pane == .screenRecording
                ? .required : .optional,
            statusPresentation: row.statusPresentation,
            showsSettingsButton: row.showsSettingsButton
        )
    }
}

/// True when there is at least one step and every required one is granted.
public func onboardingIsComplete(_ steps: [OnboardingStep]) -> Bool {
    !steps.isEmpty
        && steps.filter { $0.requirement == .required }.allSatisfy { $0.status == .granted }
}

/// True once an engine is serving: the installed one, a development one,
/// or the previous one a failed update restored. Only then can maxd read
/// the grants; before that its silence is not a missing grant.
public func setupCanReadGrants(_ stage: EngineInstallStage) -> Bool {
    switch stage {
    case .ready, .development, .restored: return true
    case .idle, .preparing, .starting, .awaitingApproval, .failed, .recoveryBlocked: return false
    }
}

/// Whether the welcome window should open at launch: only once the engine
/// can read the grants, the read succeeded (`isComplete` is not nil), a
/// required grant is missing, and the owner has not kept the window closed.
///
/// `isComplete` is nil until a read succeeds, for "not read yet" and for
/// "the read failed": unknown never reads as incomplete. When the engine
/// never starts, the menu bar and the install progress already say so; the
/// welcome window stays closed.
public func shouldOpenOnboarding(
    stage: EngineInstallStage,
    isComplete: Bool?,
    dismissed: Bool
) -> Bool {
    guard setupCanReadGrants(stage), !dismissed else { return false }
    return isComplete == false
}

/// The status line for the dictation model row.
public func dictationModelStatusText(_ state: DictationModelState) -> String {
    switch state {
    case .unknown: return String(localized: "Checking…", table: "Shared", bundle: .module)
    case .installed: return String(localized: "Installed", table: "Permissions", bundle: .module)
    case .missing: return String(localized: "Not installed", table: "Permissions", bundle: .module)
    case .downloading: return String(localized: "Downloading…", table: "Permissions", bundle: .module)
    case .failed(let cause):
        return String(localized: "Could not download. \(cause)", table: "Permissions", bundle: .module)
    }
}

/// The language name for a stored dictation setting, in that language's own name.
///
/// Verbatim, never looked up in a catalog: "Türkçe" must stay "Türkçe" and
/// "English" must stay "English" in every UI locale, so the owner always
/// recognises their own language.
public func dictationLanguageName(stored: String) -> String {
    switch stored {
    case "tr-TR": return "Türkçe"
    case "en-US": return "English"
    default: return stored
    }
}
