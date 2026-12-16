import Foundation

/// How one finished scheduled run ended, as `GET /v1/feed` names it.
/// Mirrors the engine's `FeedStatus`.
///
/// An unknown status from a newer engine decodes as `.unknown` instead
/// of failing the whole feed, so the row still shows its summary.
public enum FeedStatus: OpenEnum {
    case done
    case failed
    case interrupted
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "done": self = .done
        case "failed": self = .failed
        case "interrupted": self = .interrupted
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown status round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .done: return "done"
        case .failed: return "failed"
        case .interrupted: return "interrupted"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a status this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// What a feed row's title is: the run's prompt, or the engine's own
/// fallback when no prompt is left. Mirrors the engine's `FeedTitleKind`.
///
/// An unknown kind from a newer engine decodes as `.unknown` instead
/// of failing the whole feed, so the row still shows its title.
public enum FeedTitleKind: OpenEnum {
    case prompt
    case scheduled
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "prompt": self = .prompt
        case "scheduled": self = .scheduled
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown kind round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .prompt: return "prompt"
        case .scheduled: return "scheduled"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a kind this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Why one feed row could not be read.
public enum FeedMappingError: Error, Equatable {
    case invalidDate(String)
}

extension FeedMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .invalidDate(let time):
            return String(localized: "the feed returned an invalid time: \(time)", table: "Feed", bundle: .module)
        }
    }
}

/// One finished scheduled run, as returned by `GET /v1/feed`.
///
/// The wire names are snake case. A status or title kind this app does
/// not know decodes as `.unknown` instead of failing the whole feed.
/// `titleKind` says what `title` is: the run's prompt, or the
/// engine's own fallback, so the row can format the fallback from the
/// catalog instead of showing the English text the engine kept for older
/// clients.
public struct FeedItem: Identifiable, Equatable, Sendable {
    public var id: String
    public var scheduleID: String
    public var title: String
    public var titleKind: FeedTitleKind
    public var summary: String
    public var status: FeedStatus
    public var finishedAt: Date
    public var conversationID: String
    /// The engine media id of the picture chosen from the reply's cited
    /// source pages (task 909), or nil when it had none.
    public var pictureID: String? = nil
    public var errorCode: RunErrorCode? = nil
    public var errorDetail: RunErrorDetail? = nil

    public init(
        id: String,
        scheduleID: String,
        title: String,
        titleKind: FeedTitleKind,
        summary: String,
        status: FeedStatus,
        finishedAt: Date,
        conversationID: String,
        pictureID: String? = nil
    ) {
        self.id = id
        self.scheduleID = scheduleID
        self.title = title
        self.titleKind = titleKind
        self.summary = summary
        self.status = status
        self.finishedAt = finishedAt
        self.conversationID = conversationID
        self.pictureID = pictureID
    }

    enum CodingKeys: String, CodingKey {
        case id
        case scheduleID = "schedule_id"
        case title
        case titleKind = "title_kind"
        case summary
        case status
        case finishedAt = "finished_at"
        case conversationID = "conversation_id"
        case pictureID = "picture_id"
        case errorCode = "error_code"
        case errorDetail = "error_detail"
    }
}

extension FeedItem: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let status = try container.decode(FeedStatus.self, forKey: .status)
        let titleKind = try container.decode(FeedTitleKind.self, forKey: .titleKind)
        let rawFinishedAt = try container.decode(String.self, forKey: .finishedAt)
        let finishedAt: Date
        do {
            finishedAt = try isoDate(rawFinishedAt)
        } catch {
            throw FeedMappingError.invalidDate(rawFinishedAt)
        }
        self.init(
            id: try container.decode(String.self, forKey: .id),
            scheduleID: try container.decode(String.self, forKey: .scheduleID),
            title: try container.decode(String.self, forKey: .title),
            titleKind: titleKind,
            summary: try container.decode(String.self, forKey: .summary),
            status: status,
            finishedAt: finishedAt,
            conversationID: try container.decode(String.self, forKey: .conversationID),
            pictureID: try container.decodeIfPresent(String.self, forKey: .pictureID)
        )
        errorCode = try container.decodeIfPresent(RunErrorCode.self, forKey: .errorCode)
        errorDetail = try container.decodeIfPresent(RunErrorDetail.self, forKey: .errorDetail)
    }
}

/// The status dot of a feed row: done is green, failed is destructive,
/// interrupted is amber, and a status this build does not know carries
/// no dot. The glyph itself stays monochrome.
public func feedStatusDot(_ status: FeedStatus) -> MaxTheme.ColorToken? {
    switch status {
    case .done: return .statusGreen
    case .failed: return .destructive
    case .interrupted: return .statusAmber
    case .unknown: return nil
    }
}

/// What a feed row draws at its trailing edge (task 909): the item's
/// stored picture, or no thumbnail so the row keeps the glyph it already
/// draws at its leading edge.
public enum FeedRowThumbnail: Equatable, Sendable {
    case picture(String)
    case glyph
}

/// The trailing thumbnail choice for one feed row. Pure.
public func feedRowThumbnail(for row: FeedRowModel) -> FeedRowThumbnail {
    guard let pictureID = row.pictureID, !pictureID.isEmpty else { return .glyph }
    return .picture(pictureID)
}

/// One feed row as the screens draw it: the monochrome clock glyph with
/// its status dot, the title, the summary under it and the relative finish time as meta.
public struct FeedRowModel: Identifiable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var subtitle: String
    public var meta: String
    public var icon: MaxIcon
    public var statusDot: MaxTheme.ColorToken?
    public var conversationID: String
    /// The run this row finished: tapping the row opens the schedule's
    /// home chat scrolled to that run's event line (task 567).
    public var runID: String
    /// The engine media id of the row's picture, or nil when it has none.
    public var pictureID: String?

    public init(
        id: String,
        title: String,
        subtitle: String,
        meta: String,
        icon: MaxIcon,
        statusDot: MaxTheme.ColorToken?,
        conversationID: String,
        runID: String = "",
        pictureID: String? = nil
    ) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.meta = meta
        self.icon = icon
        self.statusDot = statusDot
        self.conversationID = conversationID
        self.runID = runID
        self.pictureID = pictureID
    }
}

/// The title a feed row shows, in the given locale.
///
/// A prompt title uses the plain preview; the engine's own fallback formats
/// from the catalog, so a Turkish screen never shows the English text the
/// engine kept in `title` for older clients.
public func feedTitleText(for item: FeedItem, locale: Locale) -> String {
    switch item.titleKind {
    case .prompt, .unknown:
        return markdownPreview(item.title)
    case .scheduled:
        return String(localized: LocalizedStringResource("Scheduled work", table: "Shared", locale: locale, bundle: .module))
    }
}

/// Preview the stored summary unless Chat and Activity have localized error copy.
public func feedSummaryText(for item: FeedItem, locale: Locale) -> String {
    if item.status == .done || item.status.isUnknown { return markdownPreview(item.summary) }
    let code = item.errorCode ?? (item.status == .interrupted ? .interrupted : .unavailable)
    return runErrorText(
        for: MessageFailureOut(code: code, message: item.summary, errorDetail: item.errorDetail),
        locale: locale
    )
}

/// Maps one feed item to its row. Pure: the caller passes the clock.
public func feedRowModel(_ item: FeedItem, now: Date, calendar: Calendar, locale: Locale) -> FeedRowModel {
    FeedRowModel(
        id: item.id,
        title: feedTitleText(for: item, locale: locale),
        subtitle: feedSummaryText(for: item, locale: locale),
        meta: relativeTimeText(item.finishedAt, now: now, calendar: calendar, locale: locale),
        icon: .clock,
        statusDot: feedStatusDot(item.status),
        conversationID: item.conversationID,
        runID: item.id,
        pictureID: item.pictureID
    )
}
