import SwiftUI
import MaxKit

/// One destination in the drawer's "TABS" list.
struct DrawerTab: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let icon: MaxIcon
}

/// The drawer behind the menu button: the assistant's name, the tabs, "Create space", the
/// channels, the side chats, and the footer with settings, search and compose.
///
/// See `docs/design.md`, "Drawer (menu)". The drawer slides over the chat from the left.
struct DrawerView: View {

    let tabs: [DrawerTab]
    let selectedID: String
    /// The side chats for the search text, newest first, without the open chat.
    let sideChats: [DrawerSideChat]
    /// Why the side chat list could not load or a rename failed.
    let sideChatsFailure: String?
    @Binding var searchText: String
    let onSelect: (String) -> Void
    let onSearch: (String) -> Void
    let onOpenSideChat: (String) -> Void
    let onRenameSideChat: (String, String) -> Void
    let onSettings: () -> Void
    let onNewChat: () -> Void

    /// The chat being renamed, and the title the alert's field holds.
    @State private var renamingID: String?
    @State private var renameDraft = ""

    init(
        tabs: [DrawerTab],
        selectedID: String,
        sideChats: [DrawerSideChat],
        sideChatsFailure: String?,
        searchText: Binding<String>,
        onSelect: @escaping (String) -> Void,
        onSearch: @escaping (String) -> Void,
        onOpenSideChat: @escaping (String) -> Void,
        onRenameSideChat: @escaping (String, String) -> Void,
        onSettings: @escaping () -> Void,
        onNewChat: @escaping () -> Void
    ) {
        self.tabs = tabs
        self.selectedID = selectedID
        self.sideChats = sideChats
        self.sideChatsFailure = sideChatsFailure
        _searchText = searchText
        self.onSelect = onSelect
        self.onSearch = onSearch
        self.onOpenSideChat = onOpenSideChat
        self.onRenameSideChat = onRenameSideChat
        self.onSettings = onSettings
        self.onNewChat = onNewChat
    }

    private static let sideChatsAnchor = "side-chats"

    var body: some View {
        VStack(alignment: .leading, spacing: MaxTheme.Spacing.drawerSectionGap) {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: MaxTheme.Spacing.drawerSectionGap) {
                        MaxTheme.text("Max", style: .profileName)
                        tabsSection
                        createSpace
                        sideChatsSection.id(Self.sideChatsAnchor)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .scrollBounceBehavior(.basedOnSize)
                // The keyboard covers the lower half: bring the results into view.
                .onChange(of: searchText) { _, newValue in
                    guard sideChatSearchQuery(newValue) != nil else { return }
                    withAnimation { proxy.scrollTo(Self.sideChatsAnchor, anchor: .top) }
                }
            }
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .onChange(of: searchText) { _, newValue in
            onSearch(newValue)
        }
        .alert(
            "Rename chat",
            isPresented: Binding(
                get: { renamingID != nil },
                set: { isPresented in if !isPresented { renamingID = nil } }
            )
        ) {
            TextField("Title", text: $renameDraft)
                .accessibilityLabel("Chat title")
            Button("Cancel", role: .cancel) { renamingID = nil }
            Button("Save") {
                let id = renamingID
                renamingID = nil
                if let id { onRenameSideChat(id, renameDraft) }
            }
        } message: {
            MaxTheme.text("Use 1 to 120 characters.", style: .caption)
        }
    }

    // MARK: - Tabs

    private var tabsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text("Tabs", style: .sectionHeader)
            VStack(spacing: 0) {
                ForEach(tabs) { tab in
                    tabRow(tab)
                }
            }
        }
    }

    /// One destination: a 40 pt row in a 44 pt touch target, with the current one in a
    /// `surfaceMuted` capsule that reaches past the icon on the left and stops short on the right.
    private func tabRow(_ tab: DrawerTab) -> some View {
        Button {
            onSelect(tab.id)
        } label: {
            HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                tab.icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: MaxTheme.Spacing.drawerIconColumn, alignment: .leading)
                MaxTheme.verbatim(tab.title, style: .body)
                Spacer(minLength: 0)
            }
            .frame(height: MaxTheme.Spacing.drawerRowHeight)
            .background {
                if tab.id == selectedID {
                    Capsule()
                        .fill(MaxTheme.ColorToken.surfaceMuted.color)
                        .padding(.leading, -DrawerMetrics.selectedHighlightLeadingOverhang)
                        .padding(.trailing, DrawerMetrics.selectedHighlightTrailingInset)
                }
            }
            .frame(height: DrawerMetrics.rowTouchHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(tab.title)
        .accessibilityAddTraits(tab.id == selectedID ? [.isSelected] : [])
    }

    /// "Create space" and the paragraph under it, between full-width dividers.
    private var createSpace: some View {
        VStack(alignment: .leading, spacing: 8) {
            RowDivider()
            Button {
                // The space editor lands with the spaces API.
            } label: {
                HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                    MaxIcon.squarePlus.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .frame(width: MaxTheme.Spacing.drawerIconColumn, alignment: .leading)
                    MaxTheme.text("Create space", style: .body)
                    Spacer(minLength: 0)
                }
                .frame(height: MaxTheme.Spacing.drawerRowHeight)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Create space")
            MaxTheme.text(
                "Spaces keep the tabs for one task together.",
                style: .rowSubtitle,
                color: .textSecondary
            )
        }
    }

    // MARK: - Side chats

    /// "SIDE CHATS": one row per conversation other than the open one, or the caption
    /// when there are none. A row opens the chat; a long press renames it.
    private var sideChatsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            RowDivider()
            MaxTheme.text("Side chats", style: .sectionHeader)
            if sideChats.isEmpty {
                MaxTheme.text(
                    sideChatSearchQuery(searchText) == nil
                        ? "Chats you start show up here." : "No chats match your search.",
                    style: .rowSubtitle,
                    color: .textSecondary
                )
            } else {
                VStack(spacing: 0) {
                    ForEach(sideChats) { chat in
                        sideChatRow(chat)
                    }
                }
            }
            if let failure = sideChatsFailure {
                MaxTheme.verbatim(failure, style: .caption, color: .destructive)
            }
        }
    }

    private func sideChatRow(_ chat: DrawerSideChat) -> some View {
        Button {
            onOpenSideChat(chat.id)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(chat.title, style: .body)
                    .lineLimit(1)
                if let preview = chat.preview {
                    MaxTheme.verbatim(preview, style: .rowSubtitle, color: .textSecondary)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, MaxTheme.Spacing.drawerIconColumn + MaxTheme.Spacing.drawerRowSpacing)
            .padding(.vertical, 6)
            .frame(minHeight: DrawerMetrics.rowTouchHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(chat.preview.map { "\(chat.title). \($0)" } ?? chat.title)
        .accessibilityHint("Opens the chat")
        .accessibilityAction(named: "Rename") {
            beginRename(chat)
        }
        .simultaneousGesture(
            LongPressGesture(minimumDuration: 0.5).onEnded { _ in
                beginRename(chat)
            }
        )
    }

    private func beginRename(_ chat: DrawerSideChat) {
        renameDraft = chat.title
        renamingID = chat.id
    }

    // MARK: - Footer

    private var footer: some View {
        HStack(spacing: 12) {
            CircleIconButton(
                icon: .settings,
                label: String(localized: "Open settings"),
                diameter: drawerButtonSize,
                action: onSettings
            )
            searchField
            CircleIconButton(
                icon: .squarePen,
                label: String(localized: "Start a new chat"),
                diameter: drawerButtonSize,
                action: onNewChat
            )
        }
    }

    /// The search capsule, now a real field: typing filters the side chats.
    private var searchField: some View {
        HStack(spacing: 8) {
            MaxIcon.search.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            TextField(
                "Search",
                text: $searchText,
                prompt: MaxTheme.text("Search", style: .body, color: .textSecondary)
            )
            .textFieldStyle(.plain)
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .autocorrectionDisabled()
            .textInputAutocapitalization(.never)
            .submitLabel(.search)
            .accessibilityLabel("Search chats")
        }
        .padding(.horizontal, 14)
        .frame(height: drawerButtonSize)
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
    }

    /// The footer circles, at the sheet's 44 pt size.
    private var drawerButtonSize: CGFloat { 44 }
}
