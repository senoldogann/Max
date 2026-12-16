import MaxKit
import SwiftUI

/// The frame every Mac content page shares (`docs/mac-design.md`,
/// "Content pages", step 5): a large bold title top-left in the centered
/// page column, an optional trailing control and a round `ellipsis`
/// button top-right holding the page's actions, and the page's own
/// scrolling content below. The frame owns the title row only; the
/// content keeps its scroll view, its soft top edge and its session, and
/// centers itself in the same `pageColumnWidth` column (the framed
/// variants of the shared screens do).
struct MacPageFrame<Trailing: View, MenuContent: View, Content: View>: View {
    private let title: LocalizedStringResource
    /// The page's identifier stem: the title is `<identifier>-title`,
    /// the ellipsis button `<identifier>-menu`.
    private let identifier: String
    /// The page title's size, scaling with Dynamic Type from its 34 pt
    /// base (`macPageTitle`); the frame is its only use site.
    @ScaledMetric(relativeTo: .largeTitle) private var titleSize: CGFloat = 34
    private let trailing: Trailing
    private let menu: MenuContent
    private let content: Content

    init(
        title: LocalizedStringResource,
        identifier: String,
        @ViewBuilder trailing: () -> Trailing,
        @ViewBuilder menu: () -> MenuContent,
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.identifier = identifier
        self.trailing = trailing()
        self.menu = menu()
        self.content = content()
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            content
        }
        .background(MaxTheme.ColorToken.background.color)
    }

    /// The title row, aligned with the content column under it: the same
    /// maximum width and side margin the framed screens pad their rows
    /// with, so the title and the rows share a leading edge.
    private var header: some View {
        HStack(alignment: .center, spacing: 12) {
            MaxTheme.text(title, style: .macPageTitle, scaledSize: titleSize)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("\(identifier)-title")
            Spacer(minLength: 8)
            trailing
            ellipsisMenu
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, 24)
        .padding(.bottom, MaxTheme.Spacing.listRowVertical)
        .frame(maxWidth: MaxTheme.Spacing.pageColumnWidth)
        .frame(maxWidth: .infinity)
    }

    /// The page's actions behind the round ellipsis button, drawn like
    /// the schedules plus circle so the title row's controls match.
    private var ellipsisMenu: some View {
        Menu {
            menu
        } label: {
            MaxIcon.more.view(size: 20)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: 32, height: 32)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                .frame(
                    width: MaxTheme.Spacing.minTouchTarget,
                    height: MaxTheme.Spacing.minTouchTarget
                )
                .contentShape(Circle())
        }
        .menuIndicator(.hidden)
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text("Page actions"))
        .accessibilityIdentifier("\(identifier)-menu")
    }
}

extension MacPageFrame where Trailing == EmptyView {
    /// A page frame without a trailing control beside the ellipsis.
    init(
        title: LocalizedStringResource,
        identifier: String,
        @ViewBuilder menu: () -> MenuContent,
        @ViewBuilder content: () -> Content
    ) {
        self.init(title: title, identifier: identifier, trailing: { EmptyView() },
                  menu: menu, content: content)
    }
}
