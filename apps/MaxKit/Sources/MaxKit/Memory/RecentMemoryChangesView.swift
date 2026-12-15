import SwiftUI

/// Recent changes, shared by the iPhone profile and the Mac inspector:
/// the read-only list of committed MEMORY.md changes under the Soul and
/// Memory cards, newest first. There is no undo (the owner's scope
/// change of 2026-12-14); a forgotten entry's row names the forget
/// instead of showing text. An engine without the `memory_changes`
/// feature hides the whole section.
public struct RecentMemoryChangesView: View {
    @State private var session: MemoryChangesSession

    @MainActor
    public init(client: MaxClient) {
        _session = State(initialValue: MemoryChangesSession(client: client))
    }

    public var body: some View {
        Group {
            if session.isAvailable {
                VStack(alignment: .leading, spacing: 12) {
                    MaxTheme.text(localized("Recent changes", table: "Memory"), style: .rowTitle)
                    content
                }
                .accessibilityIdentifier("recent-memory-changes")
            }
        }
        .task { await session.loadIfStale(now: .now) }
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && !session.hasLoaded {
            ProgressView()
                .frame(maxWidth: .infinity)
                .accessibilityLabel(Text(localized("Loading recent changes", table: "Memory")))
        } else if let failure = session.failure, !session.hasLoaded {
            MaxStateView(
                icon: .alert,
                title: localized("Couldn’t load recent changes", table: "Memory"),
                failure: failure, action: retry
            )
        } else {
            if let failure = session.failure {
                MaxInlineError(message: failure, action: retry)
            }
            if session.changes.isEmpty {
                MaxTheme.text(
                    localized("No memory changes yet.", table: "Memory"), style: .rowSubtitle
                )
            } else {
                SettingsCard {
                    ForEach(session.changes) { change in
                        if change.id != session.changes.first?.id {
                            SettingsDivider()
                        }
                        RecentMemoryChangeRow(change: change)
                    }
                    if session.hasMore {
                        SettingsDivider()
                        showMoreButton
                    }
                }
            }
        }
    }

    private var showMoreButton: some View {
        Button {
            Task { await session.loadMore() }
        } label: {
            HStack {
                MaxTheme.text(localized("Show more", table: "Memory"), style: .body)
                Spacer()
                if session.isLoadingMore {
                    ProgressView()
                }
            }
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(session.isLoadingMore)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .accessibilityIdentifier("recent-memory-changes-more")
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }
}

/// One change: the entry text it left (or the text it removed, or the
/// name of a forget or an owner save), then what happened, where, and
/// when after a dot.
private struct RecentMemoryChangeRow: View {
    let change: MemoryChange

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.verbatim(memoryChangeTitle(for: change, locale: .current), style: .body)
            if let detail = memoryChangeDetail(for: change) {
                MaxTheme.verbatim(detail, style: .caption)
                    .lineLimit(2)
            }
            MaxTheme.verbatim(
                memoryChangeCaption(
                    for: change, now: .now, calendar: .current, locale: .current
                ),
                style: .caption
            )
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 12)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("recent-memory-change-\(change.id)")
    }
}

/// The row's first line: the text the change left in memory, the text it
/// removed, or the name of a text-less row. A forget never shows text.
func memoryChangeTitle(for change: MemoryChange, locale: Locale) -> String {
    if change.isForget {
        return String(localized: LocalizedStringResource("Forgot one entry", table: "Memory", locale: locale, bundle: .module))
    }
    switch change.op {
    case .ownerSave:
        return String(localized: LocalizedStringResource("You edited memory", table: "Memory", locale: locale, bundle: .module))
    case .tidy:
        return String(localized: LocalizedStringResource("Memory tidied", table: "Memory", locale: locale, bundle: .module))
    default:
        return change.afterText ?? change.beforeText
            ?? String(localized: LocalizedStringResource("Memory changed", table: "Memory", locale: locale, bundle: .module))
    }
}

/// The row's second line: the text an update or merge replaced, when it
/// differs from the title. Nil when there is nothing more to say.
func memoryChangeDetail(for change: MemoryChange) -> String? {
    guard let before = change.beforeText, let after = change.afterText, before != after
    else { return nil }
    return before
}

/// The row's caption: what happened, the section it touched, and when,
/// joined by dots. A move names both sections.
func memoryChangeCaption(
    for change: MemoryChange, now: Date, calendar: Calendar, locale: Locale
) -> String {
    var parts = [memoryChangeVerb(for: change, locale: locale)]
    if let section = change.section {
        if change.op == .move, let before = change.sectionBefore, before != section {
            parts.append("\(before) → \(section)")
        } else {
            parts.append(section)
        }
    }
    parts.append(relativeTimeText(change.createdAt, now: now, calendar: calendar, locale: locale))
    return parts.joined(separator: " · ")
}

/// The caption's verb for one change.
func memoryChangeVerb(for change: MemoryChange, locale: Locale) -> String {
    switch change.op {
    case .add: return String(localized: LocalizedStringResource("Added", table: "Memory", locale: locale, bundle: .module))
    case .update: return String(localized: LocalizedStringResource("Updated", table: "Memory", locale: locale, bundle: .module))
    case .move: return String(localized: LocalizedStringResource("Moved", table: "Memory", locale: locale, bundle: .module))
    case .remove: return String(localized: LocalizedStringResource("Removed", table: "Memory", locale: locale, bundle: .module))
    case .merge: return String(localized: LocalizedStringResource("Merged", table: "Memory", locale: locale, bundle: .module))
    case .ownerSave: return String(localized: LocalizedStringResource("Edited by you", table: "Memory", locale: locale, bundle: .module))
    case .tidy: return String(localized: LocalizedStringResource("Tidied", table: "Memory", locale: locale, bundle: .module))
    case .unknown: return String(localized: LocalizedStringResource("Changed", table: "Memory", locale: locale, bundle: .module))
    }
}
