import SwiftUI
import MaxKit

/// Static samples for the profile segments without real data yet. They show the layout only.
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

struct LiveViewSample: View {

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
                MaxIcon.monitor.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 32, height: 32)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
            }
            .frame(height: 160)
            .accessibilityElement()
            .accessibilityLabel("Desktop preview")
            MaxTheme.text("Chrome, two tabs", style: .caption)
            Button {
                // The live view lands with the screencast client.
            } label: {
                // The label reads on the inverted capsule, like the owner's bubble.
                MaxTheme.text("Open browser", style: .body, color: .background)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                    .background(MaxTheme.ColorToken.userBubble.color, in: Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Open browser")
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }
}

struct SoulAndMemorySample: View {

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(SampleData.soulAndMemory) { card in
                VStack(alignment: .leading, spacing: 8) {
                    LinearGradient(
                        colors: [
                            MaxTheme.ColorToken.surfaceMuted.color,
                            MaxTheme.ColorToken.statusBlue.color.opacity(0.25),
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                    .frame(height: 96)
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(alignment: .topTrailing) {
                        card.icon.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: 16, height: 16)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                            .padding(10)
                            .accessibilityHidden(true)
                    }
                    MaxTheme.text(card.title, style: .cardTitle)
                    MaxTheme.text(card.summary, style: .rowSubtitle)
                    MaxTheme.text(card.updated, style: .cardMeta)
                }
                .padding(MaxTheme.Spacing.screenMargin)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                )
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(card.title). \(card.summary). \(card.updated)")
            }
        }
    }
}
