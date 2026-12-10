import SwiftUI
import MaxKit

/// Static sample for the profile segment without real data yet. It shows the layout only.
struct ApprovalsSample: View {

    var body: some View {
        VStack(spacing: 12) {
            ForEach(SampleData.approvals) { item in
                VStack(alignment: .leading, spacing: 6) {
                    MaxTheme.text(item.title, style: .rowTitle)
                    MaxTheme.text(item.asked, style: .caption)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(MaxTheme.Spacing.listRowVertical)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                )
                .accessibilityElement(children: .combine)
            }
        }
    }
}
