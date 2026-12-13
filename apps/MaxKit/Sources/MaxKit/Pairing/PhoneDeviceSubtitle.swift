import Foundation

/// The line under a device's name in the iPhone's Devices list.
///
/// The phone names each device from where the owner holds it: the Mac is the
/// one Max runs on (never "This Mac", which is wrong on a phone), the paired
/// device in hand is "This iPhone", and any other paired device says when Max
/// last saw it. "Paired device" is left out: every row but the Mac is one.
public func phoneDeviceSubtitle(
    for device: Device, now: Date, calendar: Calendar, locale: Locale
) -> String {
    switch device.kind {
    case .local:
        return String(
            localized: LocalizedStringResource(
                "The Mac running Max", locale: locale, bundle: .module
            )
        )
    case .paired where device.current:
        return String(
            localized: LocalizedStringResource("This iPhone", locale: locale, bundle: .module)
        )
    case .paired, .unknown:
        guard let lastSeenAt = device.lastSeenAt, let date = try? isoDate(lastSeenAt) else {
            return String(
                localized: LocalizedStringResource("Never seen", locale: locale, bundle: .module)
            )
        }
        let when = relativeTimeText(date, now: now, calendar: calendar, locale: locale)
        return String(
            localized: LocalizedStringResource(
                "Last seen: \(when)", locale: locale, bundle: .module
            )
        )
    }
}
