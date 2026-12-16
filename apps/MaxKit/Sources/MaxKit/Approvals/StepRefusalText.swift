import Foundation

/// The refused step's words, from the engine's closed reason and card
/// title kind through the catalog (en + tr), so the row is in the
/// owner's language and no engine-written sentence reaches it.
///
/// The title names the step the way its approval card would have,
/// as a statement instead of the card's question. The reason line
/// under it follows the resolved card's status caption ("Denied"):
/// one quiet line saying why the step did not happen. An unknown
/// reason reads as the generic line, and an unknown title kind as
/// "This step". The control and goal arguments always arrive empty
/// and are never named, even if a newer engine sent them: they carry
/// page and owner text.
public func stepRefusalTitleText(_ refusal: StepRefusal, locale: Locale) -> String {
    let args = refusal.titleArgs
    switch refusal.titleKey {
    case .browserOpenSite:
        return args.site.isEmpty
            ? refusalText("Opening this site", locale: locale)
            : refusalText("Opening the site \(args.site)", locale: locale)
    case .browserReadSite:
        return args.site.isEmpty
            ? refusalText("Reading this site", locale: locale)
            : refusalText("Reading \(args.site)", locale: locale)
    case .browserUseControl:
        return args.site.isEmpty
            ? refusalText("Acting in the browser", locale: locale)
            : refusalText("Acting on \(args.site)", locale: locale)
    case .browserSubmitForm:
        return args.site.isEmpty
            ? refusalText("Submitting this form", locale: locale)
            : refusalText("Submitting the form on \(args.site)", locale: locale)
    case .desktopReadApp:
        return args.app.isEmpty
            ? refusalText("Reading this app", locale: locale)
            : refusalText("Reading the app \(displayName(forBundleID: args.app))", locale: locale)
    case .desktopControlApp:
        return args.app.isEmpty
            ? refusalText("Controlling this app", locale: locale)
            : refusalText("Controlling \(displayName(forBundleID: args.app))", locale: locale)
    case .settingsChange:
        return args.app.isEmpty
            ? refusalText("Changing system settings", locale: locale)
            : refusalText(
                "Changing settings in \(displayName(forBundleID: args.app))", locale: locale
            )
    case .memoryAppend:
        return args.file.isEmpty
            ? refusalText("Appending to its memory", locale: locale)
            : refusalText("Appending to \(args.file)", locale: locale)
    case .memoryEdit:
        return args.file.isEmpty
            ? refusalText("Editing its memory", locale: locale)
            : refusalText("Rewriting \(args.file)", locale: locale)
    case .goalRead:
        return refusalText("Reading your goals", locale: locale)
    case .goalUpdate:
        return refusalText("Updating this goal’s progress", locale: locale)
    case .calendarCreateEvent:
        return refusalText("Adding an event to your calendar", locale: locale)
    case .calendarCreateReminder:
        return refusalText("Adding a reminder", locale: locale)
    case .generic, .unknown:
        return refusalText("This step", locale: locale)
    }
}

/// Why the step did not happen, in one line. A policy block names the
/// categories it blocks when the wire carries them; the activity
/// feed's refusal carries none, so its line names no category.
public func stepRefusalReasonText(_ refusal: StepRefusal, locale: Locale) -> String {
    switch refusal.reason {
    case .blockedByPolicy:
        if refusal.categories.isEmpty {
            return refusalText("Blocked by your policy", locale: locale)
        }
        let categories = approvalCategoryLine(refusal.categories, locale: locale)
        return refusalText("Blocked by your policy (\(categories))", locale: locale)
    case .policyUnreadable:
        return refusalText("Stopped because your policy couldn’t be read", locale: locale)
    case .ownerControl:
        return refusalText("Stopped because you had control of the live view", locale: locale)
    case .hardDenied:
        return refusalText("Max never allows this", locale: locale)
    case .unshowable:
        return refusalText(
            "Stopped because it couldn’t be shown safely on a card", locale: locale
        )
    case .unknown:
        return refusalText("This step was refused", locale: locale)
    }
}

/// The title and the reason as one line, for the activity row, where
/// the run's own title already heads the row: "Opening the site
/// example.com — Blocked by your policy".
public func stepRefusalLineText(_ refusal: StepRefusal, locale: Locale) -> String {
    let title = stepRefusalTitleText(refusal, locale: locale)
    let reason = stepRefusalReasonText(refusal, locale: locale)
    return "\(title) — \(reason)"
}

private func refusalText(_ value: String.LocalizationValue, locale: Locale) -> String {
    String(localized: LocalizedStringResource(value, table: "Approvals", locale: locale, bundle: .module))
}
