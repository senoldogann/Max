import SwiftUI

/// The frame every main list screen (Feed, Ideas, Goals) shares, so their
/// titles, margins, background and scroll edges cannot drift apart again.

/// The scrolling body of a main screen: a full-width leading column with the
/// 16 pt side margin and 32 pt between sections, soft scroll edges at the top
/// and under the floating tab bar, and pull to refresh.
public struct MaxScreenScroll<Content: View>: View {
    private let refresh: @Sendable () async -> Void
    /// The Mac column measure: the chat width by default, the wider page
    /// column inside the Mac page frame.
    private let columnWidth: CGFloat
    private let content: Content

    public init(
        refresh: @escaping @Sendable () async -> Void,
        columnWidth: CGFloat = MaxReadableColumn.width,
        @ViewBuilder content: () -> Content
    ) {
        self.refresh = refresh
        self.columnWidth = columnWidth
        self.content = content()
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
            .readableColumn(width: columnWidth)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .vertical)
        .background(MaxTheme.ColorToken.background.color)
        .refreshable { await refresh() }
    }
}

/// The title row of a main screen: the title in `screenTitle` and an
/// optional trailing control, in a row at least 44 pt tall, so the title sits
/// at the same height on every tab whether or not it has a control.
public struct MaxScreenHeader<Trailing: View>: View {
    private let title: LocalizedStringResource
    private let trailing: Trailing

    public init(title: LocalizedStringResource, @ViewBuilder trailing: () -> Trailing) {
        self.title = title
        self.trailing = trailing()
    }

    public var body: some View {
        HStack(alignment: .center, spacing: 12) {
            MaxTheme.text(title, style: .screenTitle)
                .accessibilityAddTraits(.isHeader)
            Spacer(minLength: 0)
            trailing
        }
        .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
    }
}

extension MaxScreenHeader where Trailing == EmptyView {
    /// A title row without a trailing control.
    public init(title: LocalizedStringResource) {
        self.init(title: title) { EmptyView() }
    }
}

/// A full-width list divider in the `separator` token.
public struct RowDivider: View {
    public init() {}

    public var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1)
            .accessibilityHidden(true)
    }
}
