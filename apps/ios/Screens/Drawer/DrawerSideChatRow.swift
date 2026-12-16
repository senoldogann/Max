import SwiftUI
import MaxKit

/// One side chat row in the drawer: a tap opens it, a swipe left reveals
/// Delete, and a long press offers Rename and Delete chat. Both delete
/// paths ask first, in the drawer's confirmation. The drawer is a scroll
/// view, not a list, so the swipe reveals the action behind the row by
/// taking width from the row's trailing end instead of `swipeActions`.
///
/// The swipe is a UIKit pan (`HorizontalPan`) beside the scroll view's own
/// pan. The closed row accepts only a clearly leftward pull; either
/// horizontal direction works when open. A vertical drag stays a scroll
/// (task 790). The drawer closes by scrim tap or a pan on the strip
/// beside it, never by a pan on the panel, so this swipe keeps its rows.
/// VoiceOver reaches Delete through the row's "Delete chat" action.
struct DrawerSideChatRow: View {
    let chat: DrawerSideChat
    let onOpen: () -> Void
    let onRename: () -> Void
    let onPin: ((DrawerSideChat) -> Void)?
    let onDelete: () -> Void

    /// Whether Delete rests revealed beside the row.
    @State private var isDeleteRevealed = false
    /// The width of the swipe in flight.
    @State private var dragWidth: CGFloat = 0
    /// Until when the row's tap is ignored: far in the future while a swipe
    /// is in flight, then `DrawerSwipe.tapSuppressionAfterSwipe` past its
    /// end, so the swipe's own touch-up never opens the chat.
    @State private var tapSuppressedUntil = Date.distantPast

    var body: some View {
        // The row keeps its leading edge and gives the revealed width to the
        // action at its trailing end, so the text stays readable while the
        // swipe moves: it is cut by its own one-line limit, never clipped at
        // the left edge.
        let revealed = DrawerSwipe.revealedWidth(isRevealed: isDeleteRevealed, dragWidth: dragWidth)
        HStack(spacing: 0) {
            rowButton
                .frame(maxWidth: .infinity)
            if revealed > 0 {
                deleteButton(width: revealed)
            }
        }
        .gesture(swipeGesture)
        .onDisappear {
            dragWidth = 0
            tapSuppressedUntil = .distantPast
        }
    }

    /// The action beside the row: a red capsule as tall as the row, so it
    /// reads as one shaped control instead of a square block. Its label
    /// shows once the swipe settles, so a partly revealed capsule carries
    /// no squeezed text.
    private func deleteButton(width: CGFloat) -> some View {
        Button(role: .destructive) {
            requestDelete()
        } label: {
            ZStack {
                Capsule()
                    .fill(MaxTheme.ColorToken.destructive.color)
                if isDeleteRevealed {
                    MaxTheme.text("Delete", style: .body, color: .cardText)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                }
            }
            .frame(width: width, height: DrawerMetrics.rowTouchHeight)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Delete")
        .accessibilityHidden(!isDeleteRevealed)
    }

    private var swipeGesture: HorizontalPan {
        HorizontalPan(
            begins: { DrawerSwipe.beginsSwipe(isRevealed: isDeleteRevealed, translation: $0.translation) },
            onChange: { pan in
                tapSuppressedUntil = .distantFuture
                dragWidth = pan.translation.width
            },
            onEnd: settleSwipe
        )
    }

    private func settleSwipe(_ end: HorizontalPanUpdate?) {
        let reveals = DrawerSwipe.revealsDelete(isRevealed: isDeleteRevealed, end: end)
        tapSuppressedUntil = Date().addingTimeInterval(DrawerSwipe.tapSuppressionAfterSwipe)
        withAnimation(.snappy(duration: 0.2)) {
            dragWidth = 0
            isDeleteRevealed = reveals
        }
    }

    private func requestDelete() {
        withAnimation(.snappy(duration: 0.2)) { isDeleteRevealed = false }
        onDelete()
    }

    private var rowButton: some View {
        Button {
            if Date() < tapSuppressedUntil { return }
            if isDeleteRevealed {
                withAnimation(.snappy(duration: 0.2)) { isDeleteRevealed = false }
            } else {
                onOpen()
            }
        } label: {
            rowLabel
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel)
        .accessibilityHint("Opens the chat")
        .accessibilityActions {
            if let onPin { Button(pinToggleTitle(chat)) { onPin(chat) } }
        }
        .accessibilityAction(named: "Rename") { onRename() }
        .accessibilityAction(named: "Delete chat") { requestDelete() }
        .contextMenu {
            if let onPin { Button(pinToggleTitle(chat)) { onPin(chat) } }
            Button("Rename…") { onRename() }
            Button("Delete chat", role: .destructive) { requestDelete() }
        }
    }

    /// The title and preview VoiceOver reads, naming a schedule's home
    /// chat as scheduled work before its title.
    private var accessibilityLabel: String {
        let title = chat.isScheduleHome
            ? String(localized: "Scheduled work: \(chat.title)") : chat.title
        return chat.preview.map { "\(title). \($0)" } ?? title
    }

    private var rowLabel: some View {
        HStack(alignment: .firstTextBaseline, spacing: MaxTheme.Spacing.drawerRowSpacing) {
            MaxIcon.chat.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxTheme.Spacing.drawerIconColumn, alignment: .leading)
                .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 4 }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    MaxTheme.verbatim(chat.title, style: .body)
                        .lineLimit(1)
                    Spacer(minLength: 0)
                    // The schedule glyph in its fixed slot (task 596): the
                    // chip's words are gone, so every title is cut at the
                    // same place and the rows line up.
                    ScheduleChatIcon(isScheduled: chat.isScheduleHome)
                    if chat.pinned == true { MaxIcon.pin.view(size: 12).accessibilityHidden(true) }
                }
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
        .background(MaxTheme.ColorToken.background.color)
    }
}
