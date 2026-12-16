import MaxKit
import SwiftUI

/// The label of one chat row in the command palette: icon, title and
/// snippet on one line, time trailing, the quiet fill when selected.
/// Its own view so the row's modifier chain stays cheap to type-check.
struct MacCommandPaletteRowLabel: View {
    let chat: DrawerSideChat
    let time: String?
    let isSelected: Bool

    var body: some View {
        HStack(spacing: 10) {
            MaxIcon.chat.view(size: 18)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(chat.title, style: .rowTitle)
                .lineLimit(1)
                .layoutPriority(1)
            if let preview = chat.preview {
                MaxTheme.verbatim(preview, style: .rowSubtitle)
                    .lineLimit(1)
            }
            Spacer(minLength: 8)
            ScheduleChatIcon(isScheduled: chat.isScheduleHome)
            if chat.pinned == true { MaxIcon.pin.view(size: 12).accessibilityHidden(true) }
            if let time {
                MaxTheme.verbatim(time, style: .caption, color: .textSecondary)
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .frame(height: 44)
        .macRowSelection(isSelected)
        .contentShape(Rectangle())
    }
}
