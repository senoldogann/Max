import SwiftUI
import MaxKit

/// The six icon segments of the profile sheet, in a glass capsule: the
/// bar is the floating control, the selected segment keeps its muted
/// capsule inside the glass.
struct ProfileSegmentedBar: View {

    /// One segment of the profile sheet.
    enum Segment: String, CaseIterable, Identifiable {
        case activity
        case approvals
        case liveView
        case schedules
        case library
        case soulAndMemory

        var id: String { rawValue }

        var reportSegment: ReportPanelSegment {
            switch self {
            case .activity: return .activity
            case .approvals: return .approvals
            case .liveView: return .live
            case .schedules: return .schedules
            case .library: return .library
            case .soulAndMemory: return .identity
            }
        }

        var icon: MaxIcon {
            switch self {
            case .activity: return .list
            case .approvals: return .shieldCheck
            case .liveView: return .monitor
            case .schedules: return .clockThree
            case .library: return .library
            case .soulAndMemory: return .fingerprint
            }
        }

        var label: String {
            switch self {
            case .activity: return String(localized: "Activity")
            case .approvals: return String(localized: "Approvals")
            case .liveView: return String(localized: "Live view")
            case .schedules: return String(localized: "Schedules")
            case .library: return String(localized: "Library")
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
                        // Every glyph in full ink, as in the reference: the
                        // muted capsule alone marks the selected segment.
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        // A 44 pt tall touch target; the selection capsule
                        // is drawn 4 pt inside it, 36 pt tall.
                        .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
                        .background {
                            if selection == segment {
                                Capsule()
                                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
                                    .padding(.vertical, 4)
                            }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(segment.label)
                .accessibilityAddTraits(selection == segment ? [.isSelected] : [])
                .accessibilityIdentifier("profile-segment-\(segment.rawValue)")
            }
        }
        .padding(.horizontal, 4)
        .maxGlassSurface(Capsule(), interactive: false)
    }
}
