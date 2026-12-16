import Foundation

/// The approval card's question, worded from the engine's closed title
/// kind and its typed arguments through the catalog (en + tr), so the
/// headline is in the owner's language and no engine-written sentence
/// reaches it. An unknown or missing kind reads as the generic question
/// for the category. Argument values are untrusted text and only ever
/// fill a named slot (site, app, control, goal, file).
public func approvalTitleText(
    key: ApprovalTitleKey?,
    args: ApprovalTitleArgs,
    category: ApprovalCategory,
    locale: Locale
) -> String {
    // A category this build does not know cannot be described, so no
    // title key may word it as a specific action.
    if category.isUnknown {
        return titleText("Approval needed", table: "Shared", locale: locale)
    }
    switch key ?? .generic {
    case .webFetchSend:
        let question = titleText("Max open this page?", locale: locale)
        return args.site.isEmpty ? question : question + " " + args.site
    case .browserOpenSite, .browserReadSite, .browserUseControl, .browserSubmitForm:
        return browserTitleText(key ?? .generic, args: args, locale: locale)
    case .desktopReadApp, .desktopControlApp, .settingsChange:
        return desktopTitleText(key ?? .generic, args: args, locale: locale)
    case .memoryAppend, .memoryEdit, .goalRead, .goalUpdate:
        return memoryGoalTitleText(key ?? .generic, args: args, locale: locale)
    case .calendarCreateEvent, .calendarCreateReminder:
        return calendarTitleText(key ?? .generic, args: args, category: category, locale: locale)
    case .scheduleCreate, .scheduleDelete:
        return scheduleTitleText(key ?? .generic, locale: locale)
    case .generic, .unknown:
        return genericTitleText(category: category, locale: locale)
    }
}

private func titleText(_ value: String.LocalizationValue, table: String = "Approvals", locale: Locale) -> String {
    String(localized: LocalizedStringResource(value, table: table, locale: locale, bundle: .module))
}

private func browserTitleText(
    _ key: ApprovalTitleKey, args: ApprovalTitleArgs, locale: Locale
) -> String {
    switch key {
    case .browserOpenSite:
        return args.site.isEmpty
            ? titleText("Allow Max to open this site?", locale: locale)
            : titleText("Allow Max to open \(args.site)?", locale: locale)
    case .browserReadSite:
        return args.site.isEmpty
            ? titleText("Allow Max to read this site?", locale: locale)
            : titleText("Allow Max to read \(args.site)?", locale: locale)
    case .browserUseControl:
        switch (args.control.isEmpty, args.site.isEmpty) {
        case (false, false):
            return titleText("Allow Max to use “\(args.control)” on \(args.site)?", locale: locale)
        case (false, true):
            return titleText("Allow Max to use “\(args.control)”?", locale: locale)
        case (true, false):
            return titleText("Allow Max to act on \(args.site)?", locale: locale)
        case (true, true):
            return titleText("Allow Max to act in the browser?", locale: locale)
        }
    default:
        switch (args.control.isEmpty, args.site.isEmpty) {
        case (false, false):
            return titleText(
                "Allow Max to submit the form with “\(args.control)” on \(args.site)?",
                locale: locale
            )
        case (false, true):
            return titleText(
                "Allow Max to submit the form with “\(args.control)”?", locale: locale
            )
        case (true, false):
            return titleText("Allow Max to submit the form on \(args.site)?", locale: locale)
        case (true, true):
            return titleText("Allow Max to submit this form?", locale: locale)
        }
    }
}

private func desktopTitleText(
    _ key: ApprovalTitleKey, args: ApprovalTitleArgs, locale: Locale
) -> String {
    // The engine sends the app as a bundle id; the question names it as
    // the owner knows it. The empty checks below still read the raw arg,
    // so an engine that sent no app keeps the "this app" wording.
    let app = displayName(forBundleID: args.app)
    switch key {
    case .desktopReadApp:
        return args.app.isEmpty
            ? titleText("Allow Max to read this app?", locale: locale)
            : titleText("Allow Max to read the app \(app)?", locale: locale)
    case .desktopControlApp:
        switch (args.control.isEmpty, args.app.isEmpty) {
        case (false, false):
            return titleText("Allow Max to use “\(args.control)” in \(app)?", locale: locale)
        case (false, true):
            return titleText("Allow Max to use “\(args.control)” on this Mac?", locale: locale)
        case (true, false):
            return titleText("Allow Max to control \(app)?", locale: locale)
        case (true, true):
            return titleText("Allow Max to control this app?", locale: locale)
        }
    default:
        switch (args.control.isEmpty, args.app.isEmpty) {
        case (false, false):
            return titleText(
                "Allow Max to change “\(args.control)” in \(app)?", locale: locale
            )
        case (false, true):
            return titleText(
                "Allow Max to change “\(args.control)” in system settings?", locale: locale
            )
        case (true, _):
            return titleText("Allow Max to change system settings?", locale: locale)
        }
    }
}

private func memoryGoalTitleText(
    _ key: ApprovalTitleKey, args: ApprovalTitleArgs, locale: Locale
) -> String {
    switch key {
    case .memoryAppend:
        return args.file.isEmpty
            ? titleText("Allow Max to append to its memory?", locale: locale)
            : titleText("Allow Max to append to \(args.file)?", locale: locale)
    case .memoryEdit:
        return args.file.isEmpty
            ? titleText("Allow Max to edit its memory?", locale: locale)
            : titleText("Allow Max to rewrite \(args.file)?", locale: locale)
    case .goalRead:
        return args.goal.isEmpty
            ? titleText("Allow Max to read your goals?", locale: locale)
            : titleText("Allow Max to read the goal “\(args.goal)”?", locale: locale)
    default:
        return args.goal.isEmpty
            ? titleText("Allow Max to update this goal's progress?", locale: locale)
            : titleText("Allow Max to update the progress of “\(args.goal)”?", locale: locale)
    }
}

private func calendarTitleText(
    _ key: ApprovalTitleKey, args: ApprovalTitleArgs, category: ApprovalCategory, locale: Locale
) -> String {
    switch key {
    case .calendarCreateEvent:
        return args.control.isEmpty
            ? titleText("Allow Max to add an event to your calendar?", locale: locale)
            : titleText(
                "Allow Max to add “\(args.control)” to your calendar?", locale: locale
            )
    case .calendarCreateReminder:
        return args.control.isEmpty
            ? titleText("Allow Max to add a reminder?", locale: locale)
            : titleText("Allow Max to add “\(args.control)” to your reminders?", locale: locale)
    default:
        // No calendar kind to word it with: ask the category's question
        // rather than name an action this build cannot confirm.
        return genericTitleText(category: category, locale: locale)
    }
}

private func scheduleTitleText(_ key: ApprovalTitleKey, locale: Locale) -> String {
    switch key {
    case .scheduleCreate:
        return titleText("Should Max create a schedule?", locale: locale)
    case .scheduleDelete:
        return titleText("Should Max delete a schedule?", locale: locale)
    default:
        return titleText("Approval needed", table: "Shared", locale: locale)
    }
}

private func genericTitleText(category: ApprovalCategory, locale: Locale) -> String {
    switch category {
    case .webBrowsing:
        return titleText("Allow Max to browse the web?", locale: locale)
    case .desktopControl:
        return titleText("Allow Max to control this Mac?", locale: locale)
    case .memory:
        return titleText("Allow Max to edit its memory?", locale: locale)
    case .payment:
        return titleText("Allow Max to make this payment?", locale: locale)
    case .send:
        return titleText("Allow Max to send this?", locale: locale)
    case .delete:
        return titleText("Allow Max to delete this?", locale: locale)
    case .systemSettings:
        return titleText("Allow Max to change system settings?", locale: locale)
    case .runCommands:
        return titleText("Allow Max to run a command?", locale: locale)
    case .unknown:
        return titleText("Approval needed", table: "Shared", locale: locale)
    }
}

func approvalReasonText(_ reason: String?, locale: Locale) -> String? {
    guard reason == "tainted" else { return nil }
    return titleText("Max asks even with Allow because this chat may include outside content.", locale: locale)
}
