#if os(macOS)
import Foundation

/// What this Mac does about sleep while it is plugged in: the one power
/// setting that decides whether the owner's iPhone can reach Max while
/// the Mac sits idle.
public enum MacSleepSetting: Equatable, Sendable {
    /// The Mac never sleeps on power, so it answers whenever it is on.
    case staysAwake
    /// The Mac goes to sleep after `minutes` without use on power.
    case sleepsAfter(minutes: Int)
    /// The power settings could not be read.
    case unreadable
}

/// The minutes after which this Mac sleeps on power, from `pmset`'s own
/// output; nil when that output does not say.
///
/// `pmset -g custom` prints one block per power source ("Battery Power:",
/// "AC Power:"), and the AC block is the one the phone sees while the Mac
/// is plugged in. A desktop Mac has no battery, so it prints one live list
/// instead of blocks; there the list's own `sleep` line is the setting.
/// Both are in minutes, and 0 means never.
public func acSleepMinutes(pmsetCustomOutput: String) -> Int? {
    var isInACPower = false
    var sawPowerSource = false
    var liveListMinutes: Int?
    for rawLine in pmsetCustomOutput.split(separator: "\n") {
        let line = rawLine.trimmingCharacters(in: .whitespaces)
        if line.hasSuffix("Power:") {
            sawPowerSource = true
            isInACPower = line == "AC Power:"
            continue
        }
        guard let minutes = pmsetSleepMinutes(line) else { continue }
        guard sawPowerSource else {
            liveListMinutes = minutes
            continue
        }
        if isInACPower { return minutes }
    }
    return liveListMinutes
}

/// The `sleep` value of one `pmset` line, in minutes. Other settings that
/// mention sleep, such as "Sleep On Power Button", are not this one.
private func pmsetSleepMinutes(_ line: String) -> Int? {
    let fields = line.split(whereSeparator: { $0 == " " || $0 == "\t" })
    guard fields.count >= 2, fields[0] == "sleep" else { return nil }
    return Int(fields[1])
}

/// What one `sleep` value means for the Mac's reachability.
public func macSleepSetting(acSleepMinutes: Int?) -> MacSleepSetting {
    guard let acSleepMinutes else { return .unreadable }
    return acSleepMinutes == 0 ? .staysAwake : .sleepsAfter(minutes: acSleepMinutes)
}

/// The Setup → Power row's words for one sleep setting: what the Mac does
/// when it sits idle on power, and, while it sleeps, the one thing to
/// change about it.
public struct MacSleepRowCopy: Equatable, Sendable {
    public let title: String
    public let detail: String
    /// Whether the row offers the System Settings pane that changes it.
    public let showsSettingsButton: Bool
}

/// The row's copy, in `locale`'s own words.
public func macSleepRowCopy(setting: MacSleepSetting, locale: Locale) -> MacSleepRowCopy {
    MacSleepRowCopy(
        title: String(
            localized: LocalizedStringResource(
                "Sleep when idle", table: "Permissions", locale: locale, bundle: .module
            )
        ),
        detail: macSleepRowDetail(setting: setting, locale: locale),
        showsSettingsButton: setting != .staysAwake
    )
}

/// The row's one sentence under its title.
private func macSleepRowDetail(setting: MacSleepSetting, locale: Locale) -> String {
    switch setting {
    case .staysAwake:
        return String(
            localized: LocalizedStringResource(
                "Your Mac never sleeps while it’s plugged in, so this iPhone can reach it whenever it’s on.", table: "Permissions",
                locale: locale, bundle: .module
            )
        )
    case .sleepsAfter:
        return String(
            localized: LocalizedStringResource(
                "Your Mac goes to sleep when it sits idle on power, so this iPhone can’t reach it while it sleeps. Turn that off in System Settings.", table: "Permissions",
                locale: locale, bundle: .module
            )
        )
    case .unreadable:
        return String(
            localized: LocalizedStringResource(
                "Max couldn’t read this Mac’s power settings. Check that it stays awake while it’s plugged in.", table: "Permissions",
                locale: locale, bundle: .module
            )
        )
    }
}

/// System Settings' power pane: Battery on a laptop, Energy Saver on a
/// desktop; both are the same extension, and the pane that holds
/// "Prevent automatic sleeping on power adapter when the display is off".
public var macPowerSettingsURL: URL? {
    URL(string: "x-apple.systempreferences:com.apple.Battery-Settings.extension")
}

/// This Mac's sleep setting, read when Setup appears. The read runs off the
/// main actor: pmset is a short process, but it is a process.
public func readMacSleepSetting() async -> MacSleepSetting {
    let output = await Task.detached(priority: .utility) { pmsetCustomOutput() }.value
    return macSleepSetting(
        acSleepMinutes: output.flatMap { acSleepMinutes(pmsetCustomOutput: $0) }
    )
}

/// `pmset -g custom`'s own words, or nil when it cannot be run.
private func pmsetCustomOutput() -> String? {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/pmset")
    process.arguments = ["-g", "custom"]
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    process.standardInput = FileHandle.nullDevice
    do {
        try process.run()
    } catch {
        return nil
    }
    // Read to the end before waiting, so a long answer cannot fill the pipe
    // and deadlock the process.
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { return nil }
    return String(decoding: data, as: UTF8.self)
}
#endif
