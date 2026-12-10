import SwiftUI

/// A few useful live captions near the reply, then one line when the run ends.
struct ToolActivityList: View {
    let steps: [ChatToolStep]
    let isRunning: Bool

    private let visibleLimit = 5

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let summary = toolActivitySummary(steps, isRunning: isRunning) {
                activityLine(summary, detail: nil, icon: .check)
            } else if isRunning {
                if steps.count > visibleLimit {
                    let earlier = steps.count - visibleLimit
                    let label = earlier == 1 ? "1 earlier activity" : "\(earlier) earlier activities"
                    activityLine(label, detail: nil, icon: .list)
                }
                ForEach(steps.suffix(visibleLimit)) { step in
                    activityLine(
                        step.activity.title,
                        detail: step.activity.detail,
                        icon: step.activity.surface == .browser ? .globe : .monitor
                    )
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func activityLine(_ title: String, detail: String?, icon: MaxIcon) -> some View {
        HStack(spacing: 6) {
            icon.image
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.text(title, style: .caption, color: .textSecondary)
            if let detail {
                MaxTheme.text(detail, style: .caption, color: .textSecondary)
            }
        }
        .accessibilityElement(children: .combine)
    }
}
