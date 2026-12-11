import Foundation

/// How one finished scheduled run ended, as `GET /v1/feed` names it.
/// Mirrors the engine's `FeedStatus`.
public enum FeedStatus: String, Codable, CaseIterable, Sendable {
    case done
    case failed
    case interrupted
}

/// What a feed row's title is: the run's prompt, or the engine's own
/// fallback when no prompt is left. Mirrors the engine's `FeedTitleKind`.
public enum FeedTitleKind: String, Codable, CaseIterable, Sendable {
    case prompt
    case scheduled
}

/// Why one feed row could not be read.
public enum FeedMappingError: Error, Equatable {
    case unknownStatus(String)
    case unknownTitleKind(String)
    case invalidDate(String)
}

extension FeedMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unknownStatus(let status):
            return String(localized: "the feed returned an unknown status: \(status)", bundle: .module)
        case .unknownTitleKind(let kind):
            return String(localized: "the feed returned an unknown title kind: \(kind)", bundle: .module)
        case .invalidDate(let time):
            return String(localized: "the feed returned an invalid time: \(time)", bundle: .module)
        }
    }
}

/// One finished scheduled run, as returned by `GET /v1/feed`.
///
/// The wire names are snake case, and a status or title kind this app does
/// not know fails decoding with `FeedMappingError` instead of falling back
/// to a guess. `titleKind` says what `title` is: the run's prompt, or the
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
        conversationID: String
    ) {
        self.id = id
        self.scheduleID = scheduleID
        self.title = title
        self.titleKind = titleKind
        self.summary = summary
        self.status = status
        self.finishedAt = finishedAt
        self.conversationID = conversationID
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
        case errorCode = "error_code"
        case errorDetail = "error_detail"
    }
}

extension FeedItem: Decodable {
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let rawStatus = try container.decode(String.self, forKey: .status)
        guard let status = FeedStatus(rawValue: rawStatus) else {
            throw FeedMappingError.unknownStatus(rawStatus)
        }
        let rawTitleKind = try container.decode(String.self, forKey: .titleKind)
        guard let titleKind = FeedTitleKind(rawValue: rawTitleKind) else {
            throw FeedMappingError.unknownTitleKind(rawTitleKind)
        }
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
            conversationID: try container.decode(String.self, forKey: .conversationID)
        )
        errorCode = try container.decodeIfPresent(RunErrorCode.self, forKey: .errorCode)
        errorDetail = try container.decodeIfPresent(RunErrorDetail.self, forKey: .errorDetail)
    }
}

/// The tint of a feed row's schedule glyph: done is green, failed is
/// destructive and interrupted is the badge yellow.
public func feedStatusTint(_ status: FeedStatus) -> MaxTheme.ColorToken {
    switch status {
    case .done: return .statusGreen
    case .failed: return .destructive
    case .interrupted: return .badgeYellow
    }
}

/// One feed row as the screens draw it: the clock glyph tinted by status,
/// the title, the summary under it and the relative finish time as meta.
public struct FeedRowModel: Identifiable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var subtitle: String
    public var meta: String
    public var icon: MaxIcon
    public var tint: MaxTheme.ColorToken
    public var conversationID: String

    public init(
        id: String,
        title: String,
        subtitle: String,
        meta: String,
        icon: MaxIcon,
        tint: MaxTheme.ColorToken,
        conversationID: String
    ) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
        self.meta = meta
        self.icon = icon
        self.tint = tint
        self.conversationID = conversationID
    }
}

/// The title a feed row shows, in the given locale.
///
/// A prompt title shows as it arrived; the engine's own fallback formats
/// from the catalog, so a Turkish screen never shows the English text the
/// engine kept in `title` for older clients.
public func feedTitleText(for item: FeedItem, locale: Locale) -> String {
    switch item.titleKind {
    case .prompt:
        return item.title
    case .scheduled:
        return String(localized: LocalizedStringResource("Scheduled work", locale: locale, bundle: .module))
    }
}

/// Finished replies are owner content; failed runs use the same copy as Chat and Activity.
public func feedSummaryText(for item: FeedItem, locale: Locale) -> String {
    guard item.status != .done else { return item.summary }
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
        tint: feedStatusTint(item.status),
        conversationID: item.conversationID
    )
}
