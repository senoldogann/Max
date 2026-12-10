import SwiftUI
import MaxKit

/// The five icon segments of the profile sheet, in a capsule.
struct ProfileSegmentedBar: View {

    /// One segment of the profile sheet.
    enum Segment: String, CaseIterable, Identifiable {
        case activity
        case approvals
        case liveView
        case schedules
        case soulAndMemory

        var id: String { rawValue }

        var icon: MaxIcon {
            switch self {
            case .activity: return .list
            case .approvals: return .shieldCheck
            case .liveView: return .monitor
            case .schedules: return .clockThree
            case .soulAndMemory: return .fingerprint
            }
        }

        var label: String {
            switch self {
            case .activity: return String(localized: "Activity")
            case .approvals: return String(localized: "Approvals")
            case .liveView: return String(localized: "Live view")
            case .schedules: return String(localized: "Schedules")
            case .soulAndMemory: return String(localized: "Soul and Memory")
            }
        }
    }

    @Binding var selection: Segment

    var body: some View {
        HStack(spacing: 4) {
            ForEach(Segment.allCases) { segment in
                Button {
                    selection = segment
                } label: {
                    segment.icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                        .foregroundStyle(
                            selection == segment
                                ? MaxTheme.ColorToken.textPrimary.color
                                : MaxTheme.ColorToken.textTertiary.color
                        )
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background {
                            if selection == segment {
                                Capsule().fill(MaxTheme.ColorToken.surfaceMuted.color)
                            }
                        }
                }
                .buttonStyle(.plain)
                .accessibilityLabel(segment.label)
                .accessibilityAddTraits(selection == segment ? [.isSelected] : [])
            }
        }
        .padding(4)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
    }
}
