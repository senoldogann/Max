import SwiftUI
import MaxKit

/// One destination in the drawer's "TABS" list.
struct DrawerTab: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let icon: MaxIcon
}

/// Whether the drawer can reach the chats on the Mac: with a live
/// connection it lists, searches and starts chats; without one it says
/// so, and search and compose wait for the connection.
enum DrawerChatsAvailability: Equatable {
    case available
    case unreachable
}

/// The drawer behind the menu button: the assistant's name, the tabs, the
/// side chats, and the footer with settings, search and compose.
///
/// See `docs/design.md`, "Drawer (menu)". The drawer slides over the chat from the left.
struct DrawerView: View {

    let tabs: [DrawerTab]
    let selectedID: String
    /// The side chats for the search text, newest first, without the open chat.
    let sideChats: [DrawerSideChat]
    /// Why the side chat list could not load or a rename failed.
    let sideChatsFailure: String?
    let chatsAvailability: DrawerChatsAvailability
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
        chatsAvailability: DrawerChatsAvailability,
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
        self.chatsAvailability = chatsAvailability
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
                // The side margin sits inside the scroll view, so the selected
                // tab's capsule can reach past the label column without being
                // clipped at the scroll view's edge.
                ScrollView {
                    VStack(alignment: .leading, spacing: MaxTheme.Spacing.drawerSectionGap) {
                        MaxTheme.text("Max", style: .profileName)
                        tabsSection
                        sideChatsSection.id(Self.sideChatsAnchor)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                }
                .scrollBounceBehavior(.basedOnSize)
                // The keyboard covers the lower half: bring the results into view.
                .onChange(of: searchText) { _, newValue in
                    guard sideChatSearchQuery(newValue) != nil else { return }
                    withAnimation { proxy.scrollTo(Self.sideChatsAnchor, anchor: .top) }
                }
            }
            footer
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        }
        .padding(.vertical, MaxTheme.Spacing.screenMargin)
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
    /// `surfaceMuted` capsule that overhangs the row content by 10 pt on both sides.
    private func tabRow(_ tab: DrawerTab) -> some View {
        Button {
            onSelect(tab.id)
        } label: {
            HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                rowIcon(tab.icon, size: MaxTheme.Spacing.rowIconSize, color: .textPrimary)
                MaxTheme.verbatim(tab.title, style: .body)
                Spacer(minLength: 0)
            }
            .frame(height: MaxTheme.Spacing.drawerRowHeight)
            .background {
                if tab.id == selectedID {
                    Capsule()
                        .fill(MaxTheme.ColorToken.surfaceMuted.color)
                        .padding(.leading, -DrawerMetrics.selectedHighlightLeadingOverhang)
                        .padding(.trailing, -DrawerMetrics.selectedHighlightTrailingOverhang)
                }
            }
            .frame(height: DrawerMetrics.rowTouchHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(tab.title)
        .accessibilityAddTraits(tab.id == selectedID ? [.isSelected] : [])
    }

    /// A row's outline icon, left-aligned in the drawer's 32 pt column so
    /// every label starts 56 pt from the edge.
    private func rowIcon(_ icon: MaxIcon, size: CGFloat, color: MaxTheme.ColorToken) -> some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: size, height: size)
            .foregroundStyle(color.color)
            .frame(width: MaxTheme.Spacing.drawerIconColumn, alignment: .leading)
            .accessibilityHidden(true)
    }

    // MARK: - Side chats

    /// "SIDE CHATS": one row per conversation other than the open one, or the caption
    /// when there are none or the Mac cannot be reached. A row opens the chat; a long
    /// press renames it.
    private var sideChatsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            RowDivider()
            MaxTheme.text("Side chats", style: .sectionHeader)
            if sideChats.isEmpty {
                MaxTheme.text(emptyCaption, style: .rowSubtitle, color: .textSecondary)
            } else {
                VStack(spacing: 0) {
                    ForEach(sideChats) { chat in
                        sideChatRow(chat)
                    }
                }
            }
            if let failure = sideChatsFailure {
                failureLine(failure)
            }
        }
    }

    private var emptyCaption: LocalizedStringResource {
        switch chatsAvailability {
        case .unreachable:
            return "Your chats show up here when Max is reachable again."
        case .available:
            return sideChatSearchQuery(searchText) == nil
                ? "Chats you start will show up here." : "No chats match your search."
        }
    }

    /// A load or rename failure: the red glyph, the owner's words in `caption`.
    private func failureLine(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(text, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func sideChatRow(_ chat: DrawerSideChat) -> some View {
        Button {
            onOpenSideChat(chat.id)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: MaxTheme.Spacing.drawerRowSpacing) {
                rowIcon(.chat, size: 20, color: .textSecondary)
                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 4 }
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(chat.title, style: .body)
                        .lineLimit(1)
                    if let preview = chat.preview {
                        MaxTheme.verbatim(preview, style: .rowSubtitle, color: .textSecondary)
                            .lineLimit(1)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.vertical, 8)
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

    /// Settings always opens; search and compose need the Mac, so they wait
    /// for the connection, dimmed, instead of failing on the first send.
    private var footer: some View {
        HStack(spacing: 12) {
            CircleIconButton(
                icon: .settings,
                label: String(localized: "Open settings"),
                diameter: drawerButtonSize,
                action: onSettings
            )
            searchField
                .disabled(chatsAvailability == .unreachable)
                .opacity(chatsAvailability == .unreachable ? 0.5 : 1)
            CircleIconButton(
                icon: .squarePen,
                label: String(localized: "Start a new chat"),
                diameter: drawerButtonSize,
                action: onNewChat
            )
            .disabled(chatsAvailability == .unreachable)
            .opacity(chatsAvailability == .unreachable ? 0.5 : 1)
        }
    }

    /// The search capsule, a real field: typing filters the side chats. The
    /// same `surface` fill, hairline and shadow as the circles beside it, so
    /// the footer reads as one family.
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
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .shadow(
            color: .black.opacity(MaxTheme.Shadow.circleOpacity),
            radius: MaxTheme.Shadow.circleRadius,
            y: MaxTheme.Shadow.circleY
        )
    }

    /// The footer circles, at the sheet's 44 pt size.
    private var drawerButtonSize: CGFloat { 44 }
}
