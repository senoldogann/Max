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

/// The Library segment both platforms embed (task 863): the files and
/// photos sent in chats, newest first under day headers, with the
/// All / Max made / You sent filter chips. A row whose chat is known
/// opens that chat; the media grid and the detail view are the next
/// slice. The host names the segment, so the screen has no title.
public struct LibraryScreen: View {
    @Bindable private var session: LibrarySession
    private let onOpenConversation: (String) -> Void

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
                chips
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
                .accessibilityAddTraits(session.filter == chip ? [.isSelected] : [])
                .accessibilityIdentifier("library-filter-\(chip.rawValue)")
            }
            Spacer(minLength: 0)
        }
        .padding(.bottom, 8)
    }

    @ViewBuilder
    private var content: some View {
        let shown = libraryItems(session.items, filter: session.filter)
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
                title: localized("Nothing matches this filter", table: "Library"),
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
            days(shown)
            if session.isLoadingMore {
                ProgressView()
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity)
            }
        }
    }

    private func days(_ shown: [LibraryEntry]) -> some View {
        let now = Date.now
        let sections = libraryDaySections(shown, calendar: .current)
        return ForEach(sections) { section in
            Section {
                ForEach(section.items) { item in
                    LibraryRow(item: item, onOpenConversation: onOpenConversation)
                        .onAppear {
                            if item.id == shown.last?.id {
                                Task { await session.loadMore() }
                            }
                        }
                }
            } header: {
                MaxTheme.verbatim(
                    activityDayTitle(
                        section.day, now: now, calendar: .current, locale: .current
                    ),
                    style: .rowTitle
                )
                .accessibilityAddTraits(.isHeader)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, 8)
                .background(MaxTheme.ColorToken.background.color)
            }
        }
    }

    /// The explicit way past the loaded window, with its progress:
    /// while a page loads the label gives way to a spinner and the
    /// button cannot fire twice.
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
        .disabled(session.isLoadingMore)
        .frame(maxWidth: .infinity)
        .padding(.top, 4)
        .accessibilityIdentifier("library-load-more")
    }

    private var retry: MaxStateAction {
        MaxStateAction(
            title: localized("Try again", table: "Shared"), isRunning: session.isLoading
        ) {
            Task { await session.load() }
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
/// size, who sent it and the time. A row with a chat opens it.
private struct LibraryRow: View {
    let item: LibraryEntry
    let onOpenConversation: (String) -> Void

    var body: some View {
        if let conversationID = item.conversationID {
            Button {
                onOpenConversation(conversationID)
            } label: {
                rowContent
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("library-row")
        } else {
            rowContent
                .accessibilityIdentifier("library-row")
        }
    }

    private var rowContent: some View {
        HStack(spacing: 12) {
            icon.view(size: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(item.name, style: .body)
                    .lineLimit(1)
                MaxTheme.verbatim(caption, style: .caption, color: .textSecondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            if item.conversationID != nil {
                MaxIcon.disclosure.view(size: 14)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
            }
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

    private var caption: String {
        let type = (item.name as NSString).pathExtension.uppercased()
        let size = Int64(item.size).formatted(.byteCount(style: .file))
        let time = activityRowTimeText(item.createdAt, calendar: .current, locale: .current)
        return [type, size, who, time].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var who: String {
        switch item.source {
        case .you:
            return String(localized: localized("You", table: "Chat"))
        case .max:
            return "Max"
        case .web:
            return "Web"
        case .unknown:
            return ""
        }
    }
}
