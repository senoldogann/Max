import SwiftUI
import MaxKit

/// The profile sheet: close and share circles, the avatar with its edit badge, the name and the
/// connection status, the five-segment bar, and one static sample per segment.
struct ProfileSheet: View {

    @Environment(\.dismiss) private var dismiss
    @State private var segment: ProfileSegmentedBar.Segment = .activity

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                topBar
                identity
                ProfileSegmentedBar(selection: $segment)
                sample
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
    }

    private var topBar: some View {
        HStack {
            CircleIconButton(icon: .close, label: "Close the profile") {
                dismiss()
            }
            Spacer()
            CircleIconButton(icon: .share, label: "Share the profile")
        }
    }

    private var identity: some View {
        VStack(spacing: 12) {
            avatar
            VStack(spacing: 6) {
                MaxTheme.text("Max", style: .profileName)
                connectionStatus
            }
        }
        .frame(maxWidth: .infinity)
    }

    private var avatar: some View {
        MaxAvatar()
            .overlay(alignment: .bottomTrailing) {
                MaxIcon.pencil.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: 32, height: 32)
                    .background(MaxTheme.ColorToken.surface.color, in: Circle())
                    .overlay {
                        Circle().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                    }
            }
    }

    private var connectionStatus: some View {
        HStack(spacing: 6) {
            MaxIcon.zap.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 12, height: 12)
                .foregroundStyle(MaxTheme.ColorToken.statusGreen.color)
            MaxTheme.text("Connected", style: .caption)
                .foregroundStyle(MaxTheme.ColorToken.statusGreen.color)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Connected")
    }

    @ViewBuilder
    private var sample: some View {
        switch segment {
        case .activity:
            ActivitySample()
        case .approvals:
            ApprovalsSample()
        case .liveView:
            LiveViewSample()
        case .schedules:
            SchedulesSample()
        case .soulAndMemory:
            SoulAndMemorySample()
        }
    }
}

/// Static samples for the profile sheet. They show the layout only; the data comes later.
struct ActivitySample: View {

    private let rows = [
        ("Answered the morning summary", "3 emails, 1 meeting", "10:16"),
        ("Checked the Acme dashboard", "No change since 08:02", "09:40"),
        ("Saved the invoice PDF", "Acme, November", "09:12"),
    ]

    var body: some View {
        VStack(spacing: 0) {
            ForEach(rows.indices, id: \.self) { index in
                let row = rows[index]
                HStack(alignment: .top, spacing: 12) {
                    MaxIcon.list.image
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
                        MaxTheme.text(row.0, style: .rowTitle)
                        MaxTheme.text(row.1, style: .rowSubtitle)
                    }
                    Spacer(minLength: 8)
                    MaxTheme.text(row.2, style: .caption)
                }
                .padding(.vertical, MaxTheme.Spacing.listRowVertical)
                if row.0 != rows.last?.0 {
                    RowDivider()
                }
            }
        }
        .accessibilityElement(children: .contain)
    }
}

struct ApprovalsSample: View {

    private let rows = [
        ("Send the invoice to Acme", "Asked 4 minutes ago"),
        ("Delete 12 old notes", "Asked yesterday"),
    ]

    var body: some View {
        VStack(spacing: 12) {
            ForEach(rows.indices, id: \.self) { index in
                let row = rows[index]
                VStack(alignment: .leading, spacing: 6) {
                    MaxTheme.text(row.0, style: .rowTitle)
                    MaxTheme.text(row.1, style: .caption)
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
            .accessibilityLabel("Desktop preview")
            MaxTheme.text("Chrome, two tabs", style: .caption)
            Button {
                // The live view lands with the screencast client.
            } label: {
                MaxTheme.text("Open browser", style: .body)
                    .foregroundStyle(MaxTheme.ColorToken.userBubble.contrastingColor)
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

    private let rows: [(String, MaxIcon, String, MaxTheme.ColorToken?)] = [
        ("Morning summary", .clockThree, "Every day 10:16", nil),
        ("Weekly review", .alarmClock, "Fridays 17:00", nil),
        ("City hall appointment", .alarmClock, "Tomorrow 14:30", .badgeYellow),
    ]

    var body: some View {
        VStack(spacing: 0) {
            ForEach(rows.indices, id: \.self) { index in
                let row = rows[index]
                HStack(spacing: 12) {
                    row.1.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                        .overlay(alignment: .bottomTrailing) {
                            if let badge = row.3 {
                                Circle()
                                    .fill(badge.color)
                                    .frame(width: 8, height: 8)
                            }
                        }
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 4) {
                        MaxTheme.text(row.0, style: .rowTitle)
                        MaxTheme.text(row.2, style: .caption)
                    }
                    Spacer(minLength: 0)
                    MaxTheme.text("On", style: .caption)
                }
                .padding(.vertical, MaxTheme.Spacing.listRowVertical)
                if row.0 != rows.last?.0 {
                    RowDivider()
                }
            }
        }
        .accessibilityElement(children: .contain)
    }
}

struct SoulAndMemorySample: View {

    private let cards = [
        ("Soul", "Who Max is for the owner", "Updated 12 Nov", MaxIcon.heart),
        ("Memory", "Facts Max keeps between chats", "Updated 2 Dec", MaxIcon.chat),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(cards.indices, id: \.self) { index in
                let card = cards[index]
                VStack(alignment: .leading, spacing: 8) {
                    ZStack {
                        LinearGradient(
                            colors: [
                                MaxTheme.ColorToken.surfaceMuted.color,
                                MaxTheme.ColorToken.statusBlue.color.opacity(0.25),
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    }
                    .frame(height: 96)
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(alignment: .topTrailing) {
                        card.3.image
                            .renderingMode(.template)
                            .resizable()
                            .scaledToFit()
                            .frame(width: 16, height: 16)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                            .padding(10)
                            .accessibilityHidden(true)
                    }
                    MaxTheme.text(card.0, style: .cardTitle)
                    MaxTheme.text(card.1, style: .rowSubtitle)
                    MaxTheme.text(card.2, style: .cardMeta)
                }
                .padding(MaxTheme.Spacing.screenMargin)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                )
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(card.0). \(card.1). \(card.2)")
            }
        }
    }
}
