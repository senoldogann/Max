import Foundation

/// The UserDefaults key that keeps the owner's "Later" answer for the onboarding window.
public let onboardingDismissedKey = "onboardingDismissed"

/// Where one onboarding step stands.
public enum OnboardingStepState: String, Equatable, Sendable {
    case done
    case missing
    case notAsked = "not_asked"

    /// The short status under a step's title, in the current locale.
    public var label: String {
        switch self {
        case .done: return String(localized: "Done", bundle: .module)
        case .missing: return String(localized: "Missing", bundle: .module)
        case .notAsked: return String(localized: "Not asked", bundle: .module)
        }
    }
}

/// One row of the first-launch window: a grant maxd needs, or the dictation model.
public struct OnboardingStep: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let detail: String
    public let state: OnboardingStepState
    /// The System Settings pane for a grant; nil for the dictation model.
    public let pane: PermissionPane?

    public init(
        id: String, title: String, detail: String, state: OnboardingStepState,
        pane: PermissionPane?
    ) {
        self.id = id
        self.title = title
        self.detail = detail
        self.state = state
        self.pane = pane
    }
}

/// Where the on-device dictation model stands, for the onboarding row.
public enum DictationModelState: Equatable, Sendable {
    case unknown
    case installed
    case missing
    case downloading
    case failed(String)
}

/// One engine grant as a step state: granted is done, denied is missing, the rest is not asked.
public func onboardingStepState(for permission: PermissionState) -> OnboardingStepState {
    switch permission {
    case .granted: return .done
    case .denied: return .missing
    case .notAsked: return .notAsked
    }
}

/// The dictation step is done only when the model for the stored language is installed.
public func dictationStepState(installed: Bool) -> OnboardingStepState {
    installed ? .done : .missing
}

/// What one grant lets Max do. The owner reads this next to the grant's status.
func onboardingDetail(for row: PermissionRow) -> String {
    switch row.pane {
    case .accessibility:
        return String(localized: "Lets Max read and control other apps.", bundle: .module)
    case .screenRecording:
        return String(localized: "Lets Max see the screen for desktop work.", bundle: .module)
    case .automation:
        return String(localized: "Lets Max script this app.", bundle: .module)
    }
}

/// The onboarding steps in order: Accessibility, Screen Recording, one Automation row per
/// bundle the engine reports, then the dictation model for the stored language.
///
/// Pure: the app passes the engine's grants and whether the model is installed.
public func onboardingSteps(
    permissions: Permissions, dictationModelInstalled: Bool
) -> [OnboardingStep] {
    let grants = permissionRows(permissions).map { row in
        OnboardingStep(
            id: row.id,
            title: row.title,
            detail: onboardingDetail(for: row),
            state: onboardingStepState(for: row.status),
            pane: row.pane
        )
    }
    let dictation = OnboardingStep(
        id: "dictation-model",
        title: String(localized: "Dictation model", bundle: .module),
        detail: String(
            localized: "The on-device model for your dictation language.", bundle: .module
        ),
        state: dictationStepState(installed: dictationModelInstalled),
        pane: nil
    )
    return grants + [dictation]
}

/// True only when there is at least one step and every step is done.
public func onboardingIsComplete(_ steps: [OnboardingStep]) -> Bool {
    !steps.isEmpty && steps.allSatisfy { $0.state == .done }
}

/// The status line for the dictation model row.
public func dictationModelStatusText(_ state: DictationModelState) -> String {
    switch state {
    case .unknown: return String(localized: "Checking…", bundle: .module)
    case .installed: return String(localized: "Installed", bundle: .module)
    case .missing: return String(localized: "Not installed", bundle: .module)
    case .downloading: return String(localized: "Downloading…", bundle: .module)
    case .failed(let cause):
        return String(localized: "Could not download. \(cause)", bundle: .module)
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
