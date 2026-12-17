import Foundation

/// What a widget surface says Max is doing (task 456). The words are
/// fixed and localized by the extension; the snapshot behind them holds
/// counts only, never task text (owner decision, 2026-12-16).
public enum WidgetState: String, Codable, Equatable, Sendable, CaseIterable {
    case idle
    case working
    case needsYou
    case notRunning
    case stale
}

/// The counts both apps write into the App Group for the widget and
/// Control Center extensions to read. There is no field for a task
/// title, a prompt or a reply, so no widget surface can show one.
public struct WidgetSnapshot: Codable, Equatable, Sendable {
    /// How long a snapshot may claim a live state without a refresh.
    /// The timeline reloads once at this boundary and never polls; the
    /// background updates (task 407) write the next snapshot.
    public static let staleAfter: TimeInterval = 15 * 60

    /// The timeline kind both apps reload after a write and the
    /// extensions register, spelled once so they cannot drift.
    public static let timelineKind = "dev.senoldogan.max.status"

    public var workingCount: Int
    public var needsYouCount: Int
    public var engineRunning: Bool
    public var updatedAt: Date

    public init(
        workingCount: Int,
        needsYouCount: Int,
        engineRunning: Bool,
        updatedAt: Date
    ) {
        self.workingCount = max(0, workingCount)
        self.needsYouCount = max(0, needsYouCount)
        self.engineRunning = engineRunning
        self.updatedAt = updatedAt
    }

    /// Decoded counts clamp the same way, so a damaged payload cannot
    /// put a negative count on a widget surface.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            workingCount: try container.decode(Int.self, forKey: .workingCount),
            needsYouCount: try container.decode(Int.self, forKey: .needsYouCount),
            engineRunning: try container.decode(Bool.self, forKey: .engineRunning),
            updatedAt: try container.decode(Date.self, forKey: .updatedAt)
        )
    }

    private enum CodingKeys: String, CodingKey {
        case workingCount
        case needsYouCount
        case engineRunning
        case updatedAt
    }

    /// The state a surface shows at `date`: stale wins over everything
    /// the snapshot claimed, a stopped engine wins over its last counts,
    /// and needs-you wins over working.
    public func state(at date: Date) -> WidgetState {
        if date.timeIntervalSince(updatedAt) >= Self.staleAfter {
            return .stale
        }
        if !engineRunning {
            return .notRunning
        }
        if needsYouCount > 0 {
            return .needsYou
        }
        return workingCount > 0 ? .working : .idle
    }

    /// Whether writing this snapshot over `previous` says anything
    /// new: a count or the engine state changed, or the previous
    /// write is half-way to stale and this one keeps a live app from
    /// reading as out of date. The writer dedupes on this, so the
    /// Mac poller's five-second cadence writes and reloads only on
    /// a change, plus one refresh per half stale window.
    public func replaces(_ previous: WidgetSnapshot?) -> Bool {
        guard let previous else { return true }
        if workingCount != previous.workingCount
            || needsYouCount != previous.needsYouCount
            || engineRunning != previous.engineRunning {
            return true
        }
        return updatedAt.timeIntervalSince(previous.updatedAt)
            >= Self.staleAfter / 2
    }

    /// The one reload the timeline asks for: when this snapshot turns
    /// stale. Nil once it already is, until the app writes a new one.
    public func refreshDate(after date: Date) -> Date? {
        let staleAt = updatedAt.addingTimeInterval(Self.staleAfter)
        return staleAt > date ? staleAt : nil
    }
}

/// The App Group slot the snapshot lives in. The apps save on every
/// status change and background wake-up; the extensions only load.
public struct WidgetSnapshotStore {
    /// The App Group both apps and their extensions share, the same
    /// group the share inbox uses (`ShareInbox.appGroup`).
    public static let appGroup = "group.dev.senoldogan.max"

    private static let key = "widget.snapshot.v1"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults) {
        self.defaults = defaults
    }

    /// The App Group store, or nil when the capability is not enabled.
    /// The container check is the real test, as in `ShareInbox`:
    /// `UserDefaults(suiteName:)` alone succeeds without the group and
    /// the writes would silently stay unshared.
    /// Apple platforms only: App Groups do not exist on Linux, where
    /// MaxKitCore's tests also build.
    #if canImport(Darwin)
    public static func inAppGroup() -> WidgetSnapshotStore? {
        guard
            FileManager.default.containerURL(
                forSecurityApplicationGroupIdentifier: appGroup
            ) != nil,
            let defaults = UserDefaults(suiteName: appGroup)
        else { return nil }
        return WidgetSnapshotStore(defaults: defaults)
    }
    #endif

    /// Encoding errors reach the caller; a snapshot that cannot be
    /// written is never dropped silently.
    public func save(_ snapshot: WidgetSnapshot) throws {
        let data = try JSONEncoder().encode(snapshot)
        defaults.set(data, forKey: Self.key)
    }

    /// Nil only when nothing was saved yet; a damaged payload throws
    /// instead of reading as "no snapshot".
    public func load() throws -> WidgetSnapshot? {
        guard let data = defaults.data(forKey: Self.key) else { return nil }
        return try JSONDecoder().decode(WidgetSnapshot.self, from: data)
    }

    public func clear() {
        defaults.removeObject(forKey: Self.key)
    }
}

/// The legibility rule for direction B (Frosted Liquid Prism): widget
/// text sits on a scrim over the system glass, strong enough for at
/// least 4.5:1 against a bright or busy wallpaper. Pure math, so the
/// views pick an opacity from the same numbers the tests check; the
/// rendered result is verified on a Mac, not here.
public enum WidgetScrim {
    /// The scrim opacity that brings the background to `target`
    /// contrast against the text, whichever scrim can reach it: dark
    /// under light text, light under dark text. Zero when the
    /// background already reaches the target.
    ///
    /// Compositing happens in sRGB-encoded values, so the opacity is
    /// solved there, not in linear light: a dark scrim at opacity `a`
    /// leaves every channel at most `1 - a`, and a light scrim leaves
    /// every channel at least `a`. Solving for the encoded bound that
    /// meets the target luminance therefore holds over any wallpaper
    /// color, at the price of a stronger scrim than the exact hue
    /// would need.
    public static func opacity(
        textLuminance: Double,
        backgroundLuminance: Double,
        target: Double = 4.5
    ) -> Double {
        if MaxContrast.ratio(
            textLuminance: textLuminance,
            backgroundLuminance: backgroundLuminance
        ) >= target {
            return 0
        }
        let darkReaches = MaxContrast.ratio(
            textLuminance: textLuminance,
            backgroundLuminance: 0
        ) >= target
        let lightReaches = MaxContrast.ratio(
            textLuminance: textLuminance,
            backgroundLuminance: 1
        ) >= target
        // Prefer the scrim that moves the background away from the
        // text; fall back to the other when only it can reach.
        if darkReaches, textLuminance >= backgroundLuminance || !lightReaches {
            let darkest = (textLuminance + 0.05) / target - 0.05
            return min(max(1 - encoded(darkest), 0), 1)
        }
        let lightest = target * (textLuminance + 0.05) - 0.05
        return min(max(encoded(lightest), 0), 1)
    }

    /// The sRGB-encoded channel value whose luminance is `luminance`
    /// for a gray: the inverse of `MaxContrast.luminance` on grays.
    private static func encoded(_ luminance: Double) -> Double {
        let clamped = min(max(luminance, 0), 1)
        return clamped <= 0.0031308
            ? 12.92 * clamped
            : 1.055 * pow(clamped, 1 / 2.4) - 0.055
    }
}
