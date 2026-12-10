import SwiftUI
import MaxKit

/// The profile sheet: close and share circles, the avatar with its edit badge, the name and the
/// connection status, the five-segment bar, and one static sample per segment.
struct ProfileSheet: View {

    let avatarState: AvatarState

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
            CircleIconButton(icon: .share, label: "Share the profile") {
                // Sharing lands with the profile API.
            }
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
        AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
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
            MaxTheme.text("Connected", style: .caption, color: .statusGreen)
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
