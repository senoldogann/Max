import SwiftUI

/// Which source the Library list shows: everything, only what Max made,
/// or only what the owner sent. A web download shows under All until
/// its own chip exists (task 871).
public enum LibrarySourceFilter: String, CaseIterable, Identifiable, Sendable {
    case all
    case max
    case you

    public var id: String { rawValue }
}

/// The items one source filter keeps, in the order given.
public func libraryItems(
    _ items: [LibraryEntry], filter: LibrarySourceFilter
) -> [LibraryEntry] {
    switch filter {
    case .all: return items
    case .max: return items.filter { $0.source == .max }
    case .you: return items.filter { $0.source == .you }
    }
}

/// The Library segment both platforms embed (task 863): files and
/// photos sent in chats, newest first under day headers, behind the
/// Files | Media capsule and the source filter chips. A row or a
/// cell opens the item's detail. The host names
/// the segment, so the screen has no title.
public struct LibraryScreen: View {
    @Bindable private var session: LibrarySession
    private let onOpenConversation: (String) -> Void
    @State private var detailItem: LibraryEntry?
    /// Export recheck refused (task 893): inline error shown.
    @State private var exportRefused = false

    public init(
        session: LibrarySession,
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.session = session
        self.onOpenConversation = onOpenConversation
    }

    public var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
                capsule
                chips
                if exportRefused, session.failure == nil {
                    MaxInlineError(
                        message: String(
                            localized: "Could not load this item. Try again.",
                            table: "Library", bundle: .module
                        ),
                        action: MaxStateAction(
                            title: localized("Try again", table: "Shared"),
                            isRunning: session.isLoading
                        ) {
                            exportRefused = false
                            Task { await session.load() }
                        }
                    )
                    .padding(.bottom, 8)
                    .accessibilityIdentifier("library-export-refused")
                }
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .readableColumn(width: MaxReadableColumn.width)
        }
        .background(MaxTheme.ColorToken.background.color)
        .refreshable { await session.load() }
        .accessibilityIdentifier("library-screen")
        .task(id: ObjectIdentifier(session)) {
            await session.loadIfStale(now: .now)
        }
        .onChange(of: detailItem?.id) { _, id in
            if id != nil { exportRefused = false }
        }
        .sheet(item: $detailItem) { item in
            LibraryDetail(
                item: item, loader: session.attachments,
                onOpenConversation: onOpenConversation,
                onExportRefused: {
                    exportRefused = true
                    // Reload: deleted row/preview leave too.
                    Task { await session.load() }
                }
            )
            // Keyed by loader too: after a reconnect replaces the
            // session's loader, the detail (and its @State
            // exporter) is rebuilt on the new one, so an export
            // never runs on the old pairing's loader (task 893).
            .id("\(item.id)|\(ObjectIdentifier(session.attachments))")
        }
    }

    /// The Files | Media segmented capsule: one glass track, the
    /// chosen half on the muted fill.
    private var capsule: some View {
        HStack(spacing: 2) {
            ForEach(LibraryTab.allCases) { tab in
                Button {
                    session.tab = tab
                } label: {
                    MaxTheme.text(
                        tab.title, style: .namePill,
                        color: session.tab == tab ? .textPrimary : .textSecondary
                    )
                    .frame(maxWidth: .infinity, minHeight: 38)
                    .background {
                        if session.tab == tab {
                            Capsule().fill(MaxTheme.ColorToken.surfaceMuted.color)
                        }
                    }
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .accessibilityAddTraits(session.tab == tab ? [.isSelected] : [])
                .accessibilityIdentifier("library-tab-\(tab.rawValue)")
            }
        }
        .padding(3)
        .maxGlassSurface(Capsule(), interactive: false)
        .padding(.top, 8)
        .padding(.bottom, 12)
    }

    private var chips: some View {
        HStack(spacing: 8) {
            ForEach(LibrarySourceFilter.allCases) { chip in
                Button {
                    session.filter = chip
                } label: {
                    MaxTheme.text(chip.title, style: .namePill, color: .textPrimary)
                        .padding(.horizontal, 14)
                        .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                        .background {
                            Capsule().fill(
                                session.filter == chip
                                    ? MaxTheme.ColorToken.surfaceMuted.color
                                    : Color.clear
                            )
                        }
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .accessibilityAddTraits(session.filter == chip ? [.isSelected] : [])
                .accessibilityIdentifier("library-filter-\(chip.rawValue)")
            }
            Spacer(minLength: 0)
        }
        .padding(.bottom, 8)
    }

    @ViewBuilder
    private var content: some View {
        let filtered = libraryItems(session.items, filter: session.filter)
        let split = splitLibraryItems(filtered)
        let shown = session.tab == .files ? split.files : split.media
        if session.isUnavailable {
            MaxStateView(
                icon: .library,
                title: localized("The library isn’t available yet", table: "Library"),
                message: localized(
                    "Update Max on your Mac to see files and photos here.", table: "Library"
                ),
                action: nil
            )
            .accessibilityIdentifier("library-unavailable")
        } else if !session.hasLoaded && session.failure == nil {
            ProgressView()
                .padding(.vertical, MaxTheme.Spacing.sectionGap)
                .frame(maxWidth: .infinity)
        } else if let failure = session.failure, session.items.isEmpty {
            MaxStateView(
                icon: .alert,
                title: localized("Couldn’t load the library", table: "Library"),
                failure: failure, action: retry
            )
        } else if session.items.isEmpty && session.hasLoaded {
            MaxStateView(
                icon: .library,
                title: localized("Nothing here yet", table: "Library"),
                message: localized(
                    "Files and photos from your chats show up here.", table: "Library"
                ),
                action: nil
            )
            .accessibilityIdentifier("library-empty")
        } else if shown.isEmpty {
            if let failure = session.failure {
                MaxInlineError(message: failure, action: retry)
                    .padding(.bottom, 8)
            }
            // The loaded window may hold no match while older items
            // do: say so and offer Load More, instead of stopping
            // on "Nothing matches" (dot's audit of #1007).
            MaxStateView(
                icon: .library,
                title: emptyTitle,
                message: session.canLoadMore
                    ? localized("Older items are not loaded yet.", table: "Library")
                    : localized(
                        "Try another filter to see the rest of the library.",
                        table: "Library"
                    ),
                action: nil
            )
            .accessibilityIdentifier("library-filtered-empty")
            if session.canLoadMore || session.isLoadingMore {
                loadMoreButton
            }
        } else {
            if let failure = session.failure {
                MaxInlineError(message: failure, action: retry)
                    .padding(.bottom, 8)
            }
            if session.tab == .files {
                days(shown)
            } else {
                mediaDays(shown)
            }
            // The explicit way on stays under a non-empty list
            // too: a page of only the other tab's items leaves the
            // last shown item unchanged, so its onAppear alone
            // would strand the owner here.
            if session.canLoadMore || session.isLoadingMore {
                loadMoreButton
                    .padding(.vertical, 12)
            }
        }
    }

    private func days(_ shown: [LibraryEntry]) -> some View {
        let now = Date.now
        let sections = libraryDaySections(shown, calendar: .current)
        return ForEach(sections) { section in
            Section {
                ForEach(section.items) { item in
                    LibraryRow(item: item) { detailItem = item }
                        .onAppear {
                            if item.id == shown.last?.id {
                                Task { await session.loadMore() }
                            }
                        }
                }
            } header: {
                dayHeader(section.day, now: now)
            }
        }
    }

    private var emptyTitle: LocalizedStringResource {
        if session.filter != .all {
            return localized("Nothing matches this filter", table: "Library")
        }
        return session.tab == .files
            ? localized("No files yet", table: "Library")
            : localized("No media yet", table: "Library")
    }

    /// The explicit way past the loaded window, with its progress:
    /// while a page loads, a spinner replaces the label.
    private var loadMoreButton: some View {
        Button {
            Task { await session.loadMore() }
        } label: {
            Group {
                if session.isLoadingMore {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    MaxTheme.text(
                        localized("Load more", table: "Library"),
                        style: .namePill, color: .textPrimary
                    )
                }
            }
            .padding(.horizontal, 20)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .background {
                Capsule().fill(MaxTheme.ColorToken.surfaceMuted.color)
            }
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .disabled(session.isLoadingMore)
        .frame(maxWidth: .infinity)
        .padding(.top, 4)
        .accessibilityLabel(Text(localized("Load more", table: "Library")))
        .accessibilityIdentifier("library-load-more")
    }

    /// The media half: day sections of the three-column grid, the
    /// last cell growing the window as the rows' end does.
    private func mediaDays(_ shown: [LibraryEntry]) -> some View {
        let now = Date.now
        let sections = libraryDaySections(shown, calendar: .current)
        let columns = Array(
            repeating: GridItem(.flexible(), spacing: 3), count: 3
        )
        return ForEach(sections) { section in
            Section {
                LazyVGrid(columns: columns, spacing: 3) {
                    ForEach(section.items) { item in
                        LibraryMediaCell(item: item, loader: session.attachments, showWho: session.filter == .all) {
                            detailItem = item
                        }
                        .onAppear {
                            if item.id == shown.last?.id {
                                Task { await session.loadMore() }
                            }
                        }
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                .padding(.bottom, 8)
            } header: {
                dayHeader(section.day, now: now)
            }
        }
    }

    private func dayHeader(_ day: Date, now: Date) -> some View {
        MaxTheme.verbatim(
            activityDayTitle(day, now: now, calendar: .current, locale: .current),
            style: .rowTitle
        )
        .accessibilityAddTraits(.isHeader)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 8)
        .background(MaxTheme.ColorToken.background.color)
    }

    private var retry: MaxStateAction {
        MaxStateAction(
            title: localized("Try again", table: "Shared"), isRunning: session.isLoading
        ) {
            Task { await session.retry() }
        }
    }
}

extension LibrarySourceFilter {
    var title: LocalizedStringResource {
        switch self {
        case .all: return localized("All", table: "Appearance")
        case .max: return localized("Max made", table: "Library")
        case .you: return localized("You sent", table: "Library")
        }
    }
}

/// One library row: the bare glyph, the name, and a caption of type,
/// size, who sent it and the time. A tap opens the detail.
private struct LibraryRow: View {
    let item: LibraryEntry
    let onTap: () -> Void

    var body: some View {
        Button(action: onTap) {
            rowContent
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityIdentifier("library-row")
    }

    private var rowContent: some View {
        HStack(spacing: 12) {
            icon.view(size: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(item.name, style: .body)
                    .lineLimit(1)
                MaxTheme.verbatim(item.captionText, style: .caption, color: .textSecondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            MaxIcon.disclosure.view(size: 14)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
        }
        .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var icon: MaxIcon {
        if item.contentType.hasPrefix("video/") { return .play }
        if item.kind == .media { return .image }
        return .fileText
    }


}
