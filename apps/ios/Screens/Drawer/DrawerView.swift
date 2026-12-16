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
/// See `docs/design/drawer.md`, "Drawer (menu)". The drawer slides over the chat from the left.
struct DrawerView: View {

    let tabs: [DrawerTab]
    let selectedID: String
    /// The side chats for the search text, newest first, without the open chat.
    let sideChats: [DrawerSideChat]
    /// Why the side chat list could not load or a rename failed.
    let sideChatsFailure: String?
    let chatsAvailability: DrawerChatsAvailability
    /// How many things wait on the owner: the Needs you row's badge, absent at zero.
    let needsYouCount: Int
    @Binding var searchText: String
    let onSelect: (String) -> Void
    let onSearch: (String) -> Void
    let onOpenSideChat: (String) -> Void
    let onRenameSideChat: (String, String) -> Void
    let onPinSideChat: ((DrawerSideChat) -> Void)?
    let onDeleteSideChat: (String) -> Void
    let onSettings: () -> Void
    let onNewChat: () -> Void
    /// Opens the Needs you list sheet.
    let onNeedsYou: () -> Void
    /// Whether VoiceOver's focus lands on the title: true once the
    /// drawer rests open, false while the edge pan is only dragging
    /// it out and may still spring back (task 927).
    let focusesTitle: Bool

    /// The chat being renamed, and the title the alert's field holds.
    @State private var renamingID: String?
    @State private var renameDraft = ""
    /// The chat the delete confirmation is asking about.
    @State private var deletingChat: DrawerSideChat?
    /// VoiceOver lands on the drawer's title when the drawer opens, so the
    /// element that opened it never keeps the focus while it is covered
    /// (task 301).
    @AccessibilityFocusState private var titleFocused: Bool

    init(
        tabs: [DrawerTab],
        selectedID: String,
        sideChats: [DrawerSideChat],
        sideChatsFailure: String?,
        chatsAvailability: DrawerChatsAvailability,
        needsYouCount: Int,
        searchText: Binding<String>,
        onSelect: @escaping (String) -> Void,
        onSearch: @escaping (String) -> Void,
        onOpenSideChat: @escaping (String) -> Void,
        onRenameSideChat: @escaping (String, String) -> Void,
        onPinSideChat: ((DrawerSideChat) -> Void)?,
        onDeleteSideChat: @escaping (String) -> Void,
        onSettings: @escaping () -> Void,
        onNewChat: @escaping () -> Void,
        onNeedsYou: @escaping () -> Void,
        focusesTitle: Bool = true
    ) {
        self.tabs = tabs
        self.selectedID = selectedID
        self.sideChats = sideChats
        self.sideChatsFailure = sideChatsFailure
        self.chatsAvailability = chatsAvailability
        self.needsYouCount = needsYouCount
        _searchText = searchText
        self.onSelect = onSelect
        self.onSearch = onSearch
        self.onOpenSideChat = onOpenSideChat
        self.onRenameSideChat = onRenameSideChat
        self.onPinSideChat = onPinSideChat
        self.onDeleteSideChat = onDeleteSideChat
        self.onSettings = onSettings
        self.onNewChat = onNewChat
        self.onNeedsYou = onNeedsYou
        self.focusesTitle = focusesTitle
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
                            .accessibilityAddTraits(.isHeader)
                            .accessibilityFocused($titleFocused)
                        needsYouSection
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
        .onAppear { if focusesTitle { titleFocused = true } }
        .onChange(of: focusesTitle) { _, focuses in
            if focuses { titleFocused = true }
        }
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
        .deleteChatConfirmation(chat: $deletingChat, onDelete: onDeleteSideChat)
    }

    // MARK: - Needs you

    /// The first row above the destinations: everything that waits on the
    /// owner, with its count when there is any. Tapping opens the list sheet.
    private var needsYouSection: some View {
        Button(action: onNeedsYou) {
            HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                rowIcon(.bell, size: MaxTheme.Spacing.rowIconSize, color: .textPrimary)
                MaxTheme.verbatim(NeedsYouCopy.title, style: .body)
                Spacer(minLength: 0)
                if needsYouCount > 0 {
                    MaxTheme.verbatim("\(needsYouCount)", style: .caption, color: .onBadge)
                        .padding(.horizontal, 6)
                        .frame(minWidth: 22, minHeight: 22)
                        .background(MaxTheme.ColorToken.badgeYellow.color, in: Capsule())
                        .accessibilityIdentifier("needs-you-count")
                }
            }
            .frame(minHeight: MaxTheme.Spacing.drawerRowHeight)
            .frame(minHeight: DrawerMetrics.rowTouchHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel([NeedsYouCopy.title, needsYouCount > 0 ? "\(needsYouCount)" : nil].compactMap { $0 }.joined(separator: ", "))
        .accessibilityIdentifier("needs-you-row")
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

    /// One destination: at least a 40 pt row in a 44 pt touch target, with the current one in a
    /// `surfaceMuted` capsule that overhangs the row content by 10 pt on both sides.
    /// Minimum heights, not fixed ones, so the row grows with Dynamic Type
    /// instead of clipping a larger label.
    private func tabRow(_ tab: DrawerTab) -> some View {
        Button {
            onSelect(tab.id)
        } label: {
            HStack(spacing: MaxTheme.Spacing.drawerRowSpacing) {
                rowIcon(tab.icon, size: MaxTheme.Spacing.rowIconSize, color: .textPrimary)
                MaxTheme.verbatim(tab.title, style: .body)
                Spacer(minLength: 0)
            }
            .frame(minHeight: MaxTheme.Spacing.drawerRowHeight)
            .background {
                if tab.id == selectedID {
                    Capsule()
                        .fill(MaxTheme.ColorToken.surfaceMuted.color)
                        .padding(.leading, -DrawerMetrics.selectedHighlightLeadingOverhang)
                        .padding(.trailing, -DrawerMetrics.selectedHighlightTrailingOverhang)
                }
            }
            .frame(minHeight: DrawerMetrics.rowTouchHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(tab.title)
        .accessibilityAddTraits(tab.id == selectedID ? [.isSelected] : [])
        .accessibilityIdentifier("drawer-tab-\(tab.id)")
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
    /// when there are none or the Mac cannot be reached. A row opens the chat; a swipe
    /// or a long press deletes or renames it.
    private var sideChatsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            RowDivider()
            MaxTheme.text("Side chats", style: .sectionHeader)
            if sideChats.isEmpty {
                MaxTheme.text(emptyCaption, style: .rowSubtitle, color: .textSecondary)
            } else {
                VStack(spacing: 0) {
                    ForEach(sideChats) { chat in
                        DrawerSideChatRow(
                            chat: chat,
                            onOpen: { onOpenSideChat(chat.id) },
                            onRename: { beginRename(chat) },
                            onPin: onPinSideChat,
                            onDelete: { deletingChat = chat }
                        )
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
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(text, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func beginRename(_ chat: DrawerSideChat) {
        renameDraft = chat.title
        renamingID = chat.id
    }

    // MARK: - Footer

    /// Settings always opens; search and compose need the Mac, so they wait
    /// for the connection, dimmed, instead of failing on the first send.
    private var footer: some View {
        // One glass container, so the settings circle, the search capsule
        // and the compose circle blend as one material.
        MaxGlassContainer(spacing: 12) {
            HStack(spacing: 12) {
                CircleIconButton(
                    icon: .settings,
                    label: String(localized: "Open settings"),
                    diameter: drawerButtonSize,
                    action: onSettings
                )
                .accessibilityIdentifier("drawer-open-settings")
                searchField
                    .disabled(chatsAvailability == .unreachable)
                    .opacity(chatsAvailability == .unreachable ? 0.5 : 1)
                CircleIconButton(
                    icon: .squarePen,
                    label: String(localized: "Start a new chat"),
                    diameter: drawerButtonSize,
                    action: onNewChat
                )
                .accessibilityIdentifier("drawer-new-chat")
                .disabled(chatsAvailability == .unreachable)
                .opacity(chatsAvailability == .unreachable ? 0.5 : 1)
            }
        }
    }

    /// The search capsule, a real field: typing filters the side chats. The
    /// same glass as the circles beside it, so the footer reads as one family.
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
        .frame(minHeight: drawerButtonSize)
        .maxGlassSurface(Capsule())
    }

    /// The footer circles, at the sheet's 44 pt size.
    private var drawerButtonSize: CGFloat { 44 }
}
