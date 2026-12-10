import SwiftUI
import MaxKit

/// Static samples for the profile sheet. They show the layout only; the data comes later.
struct ActivitySample: View {

    var body: some View {
        VStack(spacing: 0) {
            ForEach(SampleData.activity) { item in
                HStack(alignment: .top, spacing: 12) {
                    item.icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .frame(
                            width: MaxTheme.Spacing.leadingAvatarSize,
                            height: MaxTheme.Spacing.leadingAvatarSize
                        )
                        .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 4) {
                        MaxTheme.text(item.title, style: .rowTitle)
                        MaxTheme.text(item.detail, style: .rowSubtitle)
                    }
                    Spacer(minLength: 8)
                    MaxTheme.text(item.time, style: .caption)
                }
                .padding(.vertical, MaxTheme.Spacing.listRowVertical)
                .accessibilityElement(children: .combine)
                if item.id != SampleData.activity.last?.id {
                    RowDivider()
                }
            }
        }
    }
}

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

struct SchedulesSample: View {

    var body: some View {
        VStack(spacing: 0) {
            ForEach(SampleData.schedules) { item in
                HStack(spacing: 12) {
                    ScheduleGlyph(isOneOff: item.isOneOff)
                    VStack(alignment: .leading, spacing: 4) {
                        MaxTheme.text(item.title, style: .rowTitle)
                        MaxTheme.text(item.when, style: .caption)
                    }
                    Spacer(minLength: 0)
                    MaxTheme.text("On", style: .caption)
                }
                .padding(.vertical, MaxTheme.Spacing.listRowVertical)
                .accessibilityElement(children: .combine)
                if item.id != SampleData.schedules.last?.id {
                    RowDivider()
                }
            }
        }
    }
}

/// A recurring schedule shows a clock; a one-off shows a calendar with a yellow clock badge.
struct ScheduleGlyph: View {

    private static let badgeSize: CGFloat = 14

    let isOneOff: Bool

    var body: some View {
        (isOneOff ? MaxIcon.calendar : MaxIcon.clockThree).image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .overlay(alignment: .bottomTrailing) {
                if isOneOff {
                    MaxIcon.clockThree.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .padding(2)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .frame(width: Self.badgeSize, height: Self.badgeSize)
                        .background(MaxTheme.ColorToken.badgeYellow.color, in: Circle())
                        .offset(x: Self.badgeSize / 3, y: Self.badgeSize / 3)
                }
            }
            .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
            .accessibilityHidden(true)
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
