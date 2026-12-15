import Foundation

/// Localizes every known error code. Showing the unmodified engine text is
/// the contract only for unknown codes, so a newer engine can explain them.
public func runErrorText(for failure: MessageFailureOut, locale: Locale) -> String {
    if let detail = failure.errorDetail,
        let text = specificRunError(code: failure.code, detail: detail, locale: locale)
    {
        return text
    }
    let copy: LocalizedStringResource
    switch failure.code {
    case .auth:
        copy = .init("Connect your model provider and try again.", table: "API", locale: locale, bundle: .module)
    case .entitlement:
        copy = .init("Your provider account cannot use this model.", table: "API", locale: locale, bundle: .module)
    case .quota:
        copy = .init("Your model provider’s usage limit was reached.", table: "API", locale: locale, bundle: .module)
    case .reset:
        copy = .init("Your model provider reset the run. Try again.", table: "API", locale: locale, bundle: .module)
    case .transient:
        copy = .init("The model provider could not finish. Try again.", table: "API", locale: locale, bundle: .module)
    case .malformed:
        copy = .init("The model provider returned a reply Max could not use.", table: "API", locale: locale, bundle: .module)
    case .unavailable:
        copy = .init("Max could not start this run.", table: "API", locale: locale, bundle: .module)
    case .interrupted:
        copy = .init("Max stopped before this reply finished.", table: "API", locale: locale, bundle: .module)
    case .timedOut:
        // No kind hint (an older engine, or a provider timeout): stay generic
        // rather than calling every run a scheduled one.
        copy = .init("Timed out: this took too long.", table: "API", locale: locale, bundle: .module)
    case .tooLate:
        copy = .init(
            "Skipped: this scheduled run was more than 7 days late.", table: "API",
            locale: locale, bundle: .module
        )
    case .noProgress:
        // The engine's reason names the tools it repeated; that stays in
        // the stored detail and the log, not in the owner's bubble.
        copy = .init(
            "Stopped: Max kept repeating the same step without getting further.", table: "API",
            locale: locale, bundle: .module
        )
    case .ownerHoldExpired:
        copy = .init(
            "You held control for an hour, so Max ended this run. Resume to continue.", table: "API",
            locale: locale, bundle: .module
        )
    default:
        return failure.message
    }
    return String(localized: copy)
}

private func specificRunError(code: RunErrorCode, detail: RunErrorDetail, locale: Locale) -> String? {
    let copy: LocalizedStringResource
    switch (code, detail.kind) {
    case (.quota, "quota"):
        guard let resetsAt = detail.resetsAt else { return nil }
        return quotaResetText(resetsAt: resetsAt, now: .now, locale: locale)
    case (.interrupted, "owner_stopped"):
        copy = .init("Stopped by the owner.", table: "API", locale: locale, bundle: .module)
    case (.interrupted, "engine_restarted"):
        copy = .init("Max restarted before this finished.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_chat"):
        copy = .init("Timed out: the reply took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_scheduled"):
        copy = .init("Timed out: the scheduled run took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_tidy"):
        copy = .init("Timed out: the memory tidy run took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_text_job"):
        copy = .init("Timed out: the job took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_silent"):
        copy = .init(
            "Stopped: no output and no tool activity for 10 minutes.", table: "API",
            locale: locale, bundle: .module
        )
    case (.unavailable, "schedule_provider_mismatch"):
        guard let required = detail.requiredProvider, let configured = detail.configuredProvider else { return nil }
        copy = .init(
            "Schedule requires \(required); Max is configured for \(configured).", table: "API",
            locale: locale, bundle: .module
        )
    case (.unavailable, "desktop_locked"):
        copy = .init("Unlock the Mac before using desktop controls.", table: "API", locale: locale, bundle: .module)
    case (.unavailable, "display_asleep"):
        copy = .init("Wake the Mac display before using desktop controls.", table: "API", locale: locale, bundle: .module)
    case (.unavailable, "allow_accessibility"):
        copy = .init("Allow Accessibility for Max in System Settings.", table: "API", locale: locale, bundle: .module)
    case (.unavailable, "allow_screen_recording"):
        copy = .init("Allow Screen Recording for Max in System Settings.", table: "API", locale: locale, bundle: .module)
    default:
        return nil
    }
    return String(localized: copy)
}

/// The quota sentence with the reset time, in the owner's language: the
/// provider's reset moment as a relative time, never parsed out of its
/// English message. A reset that already passed reads as the plain quota
/// sentence, since no time is left to name.
public func quotaResetText(resetsAt: Int, now: Date, locale: Locale) -> String {
    let resetDate = Date(timeIntervalSince1970: TimeInterval(resetsAt))
    guard resetDate > now else {
        return String(
            localized: LocalizedStringResource(
                "Your model provider’s usage limit was reached.", table: "API",
                locale: locale, bundle: .module
            )
        )
    }
    let formatter = RelativeDateTimeFormatter()
    formatter.locale = locale
    formatter.unitsStyle = .full
    let relative = formatter.localizedString(for: resetDate, relativeTo: now)
    return String(
        localized: LocalizedStringResource(
            "Your model provider’s usage limit was reached. It resets \(relative).", table: "API",
            locale: locale, bundle: .module
        )
    )
}
