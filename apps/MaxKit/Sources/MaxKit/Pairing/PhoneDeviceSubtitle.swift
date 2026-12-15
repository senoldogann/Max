import Foundation

/// The line under a device's name in the iPhone's Devices list.
///
/// The phone names each device from where the owner holds it: the Mac is the
/// one Max runs on (never "This Mac", which is wrong on a phone), the paired
/// device in hand is "This iPhone", and any other paired device says when Max
/// last saw it. "Paired device" is left out: every row but the Mac is one.
/// A device that holds a proof key gains "Can approve": it can approve
/// permission changes.
public func phoneDeviceSubtitle(
    for device: Device, now: Date, calendar: Calendar, locale: Locale
) -> String {
    let base: String
    switch device.kind {
    case .local:
        base = String(
            localized: LocalizedStringResource(
                "The Mac running Max", table: "Pairing", locale: locale, bundle: .module
            )
        )
    case .paired where device.current:
        base = String(
            localized: LocalizedStringResource("This iPhone", table: "Pairing", locale: locale, bundle: .module)
        )
    case .paired, .unknown:
        guard let lastSeenAt = device.lastSeenAt, let date = try? isoDate(lastSeenAt) else {
            base = String(
                localized: LocalizedStringResource("Never seen", table: "Pairing", locale: locale, bundle: .module)
            )
            return withApproveMark(base, device: device, locale: locale)
        }
        let when = relativeTimeText(date, now: now, calendar: calendar, locale: locale)
        base = String(
            localized: LocalizedStringResource(
                "Last seen: \(when)", table: "Pairing", locale: locale, bundle: .module
            )
        )
    }
    return withApproveMark(base, device: device, locale: locale)
}

/// The subtitle with "Can approve" after it, for a device that holds a
/// proof key; the subtitle itself otherwise.
private func withApproveMark(_ subtitle: String, device: Device, locale: Locale) -> String {
    guard device.proofKey else { return subtitle }
    return subtitle + " · " + String(
        localized: LocalizedStringResource("Can approve", table: "Pairing", locale: locale, bundle: .module)
    )
}
