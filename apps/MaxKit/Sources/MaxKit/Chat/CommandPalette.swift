import Foundation

/// The pure rules behind the Mac command palette (`docs/mac-design.md`,
/// "Search"): which chats it shows for a query, in which order, and how
/// the keyboard selection moves. The palette view only draws these rows;
/// the search itself is the engine's `query`, through `SideChatList`, the
/// same one the chat list panel uses.
public enum CommandPalette {
    /// How many chats the empty query lists under "Recents".
    public static let recentLimit = 8
    /// How many matches a typed query lists; the rest is a narrower query
    /// away, and a palette is read at a glance.
    public static let resultLimit = 12
}

/// The palette's rows for `query` over the chats the engine answered with.
///
/// An empty query is the recents: newest activity first, capped. A typed
/// query keeps every chat the engine matched — it matches message text the
/// row does not show, so a local filter would drop real matches — and
/// ranks them: a title starting with the query first, then a title holding
/// it, then a preview holding it, then the matches only the engine can
/// see. Inside one rank the newest activity wins. Matching folds case and
/// diacritics in `locale`, so "sohbet" finds "Sohbet" and the Turkish
/// dotted capital folds the Turkish way.
public func commandPaletteRows(
    chats: [DrawerSideChat], query: String, locale: Locale = .current
) -> [DrawerSideChat] {
    guard let query = sideChatSearchQuery(query) else {
        return Array(chats.sorted(by: newestFirst).prefix(CommandPalette.recentLimit))
    }
    let folded = fold(query, locale: locale)
    return Array(
        chats
            .map { (chat: $0, rank: rank(of: $0, foldedQuery: folded, locale: locale)) }
            .sorted { lhs, rhs in
                lhs.rank != rhs.rank ? lhs.rank < rhs.rank : newestFirst(lhs.chat, rhs.chat)
            }
            .prefix(CommandPalette.resultLimit)
            .map(\.chat)
    )
}

/// Where `↑` and `↓` land: the selection steps by `delta` and wraps at
/// both ends, so holding a direction cycles the rows instead of sticking
/// at the last one. A selection the rows have shrunk past is first pulled
/// back into range; no rows means the first row's index, ready for the
/// matches to arrive.
public func commandPaletteMovedSelection(
    _ selection: Int, by delta: Int, rowCount: Int
) -> Int {
    guard rowCount > 0 else { return 0 }
    let clamped = min(max(selection, 0), rowCount - 1)
    return ((clamped + delta) % rowCount + rowCount) % rowCount
}

/// How well one chat's shown text answers the query; lower is better.
/// The last rank is the engine's own match in older message text.
private func rank(of chat: DrawerSideChat, foldedQuery: String, locale: Locale) -> Int {
    let title = fold(chat.title, locale: locale)
    if title.hasPrefix(foldedQuery) { return 0 }
    if title.contains(foldedQuery) { return 1 }
    if let preview = chat.preview, fold(preview, locale: locale).contains(foldedQuery) {
        return 2
    }
    return 3
}

private func fold(_ text: String, locale: Locale) -> String {
    text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: locale)
}

/// Newest activity first; undated rows last, and equal dates fall back to
/// the id, so the order is the same on every load. The drawer's own order
/// (`sideChatRows`) with the same tie-break.
private func newestFirst(_ lhs: DrawerSideChat, _ rhs: DrawerSideChat) -> Bool {
    switch (lhs.activityAt, rhs.activityAt) {
    case (let left?, let right?):
        if left != right { return left > right }
    case (nil, _?):
        return false
    case (_?, nil):
        return true
    case (nil, nil):
        break
    }
    return lhs.id < rhs.id
}
