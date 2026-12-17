import MaxKitCore
import SwiftUI
import WidgetKit

/// The widget's faces: the fixed state word and a count; the Lock
/// Screen shows the count only. Medium puts the count and the Ask
/// Max button on one row, so nothing overflows at any size.
struct MaxStatusView: View {
    let entry: MaxStatusEntry

    @Environment(\.widgetFamily) private var family
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.accessibilityReduceTransparency)
    private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast

    var body: some View {
        content
            .containerBackground(for: .widget) { background }
            .widgetURL(tapURL)
    }

    @ViewBuilder private var content: some View {
        switch family {
        #if os(iOS)
        case .accessoryInline:
            Text(verbatim: "Max · \(count)")
        case .accessoryCircular:
            VStack(spacing: 0) {
                Text(verbatim: "\(count)").font(.title3.bold())
                Text(verbatim: "Max").font(.caption2)
            }
        case .accessoryRectangular:
            HStack(spacing: 8) {
                avatar(size: 28)
                Text(verbatim: "\(count)").font(.headline)
            }
        #endif
        case .systemMedium:
            VStack(alignment: .leading, spacing: 8) {
                header
                HStack(spacing: 12) {
                    countLink
                    Spacer(minLength: 8)
                    askButton
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity,
                   alignment: .topLeading)
        default:
            VStack(alignment: .leading, spacing: 8) {
                header
                countLineText
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity,
                   alignment: .topLeading)
        }
    }

    private var header: some View {
        HStack(spacing: 8) {
            avatar(size: 32)
            Text(stateWord).font(.headline)
            Spacer(minLength: 0)
        }
    }

    /// Max's real avatar from the app, not a letter badge.
    private func avatar(size: CGFloat) -> some View {
        Image("MaxAvatar")
            .resizable()
            .scaledToFit()
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }

    private var countLineText: some View {
        // Full-strength ink: the scrim rule is solved for it, and
        // secondary ink would fall under 4.5:1 on the same scrim.
        Text(countLine).font(.subheadline).lineLimit(1)
    }

    /// The needs-you count is its own tap target in medium; the
    /// whole small widget already lands there through `widgetURL`.
    @ViewBuilder private var countLink: some View {
        if entry.state == .needsYou, let approvals = MaxWidgetLink.approvals {
            Link(destination: approvals) { countLineText }
        } else {
            countLineText
        }
    }

    @ViewBuilder private var askButton: some View {
        if let ask = MaxWidgetLink.ask {
            Link(destination: ask) {
                Text("Ask Max").font(.subheadline.weight(.semibold))
                    .padding(.horizontal, 12)
                    .frame(minHeight: 44)
                    .glassEffect(.regular.interactive(), in: Capsule())
            }
        }
    }

    /// The scrim over the system glass, solved against the worst
    /// wallpaper for the text color, or the opaque card color while
    /// Reduce Transparency is on. Accessory families keep the
    /// system's vibrant background.
    @ViewBuilder private var background: some View {
        if family.isAccessory {
            Color.clear
        } else if reduceTransparency || colorSchemeContrast == .increased {
            // The opaque card color, MaxTheme's surface token spelled
            // here because the extension cannot import MaxKit.
            colorScheme == .dark
                ? Color(red: 28 / 255, green: 28 / 255, blue: 30 / 255)
                : Color.white
        } else {
            scrimColor.opacity(scrimOpacity)
        }
    }

    private var scrimColor: Color {
        colorScheme == .dark ? .black : .white
    }

    private var scrimOpacity: Double {
        let textLuminance = colorScheme == .dark ? 1.0 : 0.0
        return WidgetScrim.opacity(
            textLuminance: textLuminance,
            backgroundLuminance: textLuminance
        )
    }

    private var tapURL: URL? {
        entry.state == .needsYou ? MaxWidgetLink.approvals : MaxWidgetLink.ask
    }

    /// The count the face leads with: what needs the owner first,
    /// then the work in flight.
    private var count: Int {
        guard let snapshot = entry.snapshot else { return 0 }
        return entry.state == .needsYou
            ? snapshot.needsYouCount : snapshot.workingCount
    }

    private var stateWord: String {
        switch entry.state {
        case .idle: String(localized: "Idle")
        case .working: String(localized: "Working")
        case .needsYou: String(localized: "Needs you")
        case .notRunning: String(localized: "Not running")
        case .stale: String(localized: "Out of date")
        }
    }

    private var countLine: String {
        switch entry.state {
        case .needsYou:
            String(localized: "\(count) need you")
        case .working:
            String(localized: "\(count) tasks")
        case .idle, .notRunning, .stale:
            String(localized: "\(count) tasks")
        }
    }

}

extension WidgetFamily {
    var isAccessory: Bool {
        #if os(iOS)
        switch self {
        case .accessoryCircular, .accessoryRectangular, .accessoryInline:
            true
        default:
            false
        }
        #else
        false
        #endif
    }
}
