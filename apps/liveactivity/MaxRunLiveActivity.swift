import ActivityKit
import SwiftUI
import WidgetKit

/// The extension's only widget. Token observation and the tap deep link
/// live in the app (task 617, 3b); this target only renders pushed state.
@main
struct MaxLiveActivityBundle: WidgetBundle {
    var body: some Widget { MaxRunLiveActivity() }
}

struct MaxRunLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: MaxRunActivityAttributes.self) { context in
            LockScreenView(state: context.state)
                .widgetURL(Self.tapURL(context.attributes))
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    PhaseIcon(state: context.state).accessibilityHidden(true)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    Text(context.state.phaseWord).font(.headline)
                        .foregroundStyle(context.state.accent)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            } compactLeading: {
                PhaseIcon(state: context.state)
                    .accessibilityLabel(context.state.accessibilityText)
            } compactTrailing: {
                Text("\(context.state.stepCount)").font(.caption).foregroundStyle(context.state.accent)
                    .accessibilityHidden(true)
            } minimal: {
                PhaseIcon(state: context.state)
                    .accessibilityLabel(context.state.accessibilityText)
            }
            .widgetURL(Self.tapURL(context.attributes))
        }
    }

    /// Where a tap lands: the run's chat, scrolled to the run (task 617
    /// slice 3b parses `max://conversation/<id>?run=<id>` in MaxKit; the
    /// extension cannot import MaxKit, so the shape is spelled here).
    private static func tapURL(_ attributes: MaxRunActivityAttributes) -> URL? {
        var components = URLComponents()
        components.scheme = "max"
        components.host = "conversation"
        components.path = "/\(attributes.conversationID)"
        components.queryItems = [URLQueryItem(name: "run", value: attributes.runID)]
        return components.url
    }
}

/// The lock-screen presentation. The system owns the card's radius and
/// material; asking is the one accent, so it reads at a glance.
private struct LockScreenView: View {
    let state: MaxRunActivityAttributes.ContentState

    var body: some View {
        HStack(spacing: 12) {
            PhaseIcon(state: state).font(.title2).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: "Max").font(.headline)
                Text(state.phaseWord).font(.subheadline)
                    .foregroundStyle(state.phase == .asking ? state.accent : .secondary)
            }
            Spacer(minLength: 8)
            Text(state.stepsWord).font(.caption).foregroundStyle(.secondary)
        }
        .padding()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(state.accessibilityText)
    }
}

/// The phase glyph; pulses while working unless Reduce Motion is on. The
/// caller hides it or labels it, depending on the presentation.
private struct PhaseIcon: View {
    let state: MaxRunActivityAttributes.ContentState
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Image(systemName: state.iconName)
            .foregroundStyle(state.accent)
            .symbolEffect(.pulse, isActive: !reduceMotion && state.phase == .working)
    }
}

extension MaxRunActivityAttributes.ContentState {
    /// The phase in the owner's language; asking names what it waits for.
    var phaseWord: String {
        switch phase {
        case .starting: return String(localized: "Starting")
        case .working: return String(localized: "Working")
        case .asking:
            switch askKind {
            case .approval: return String(localized: "Needs your approval")
            case .secret: return String(localized: "Needs a secret")
            case nil: return String(localized: "Waiting for you")
            }
        case .done: return String(localized: "Done")
        case .failed: return String(localized: "Failed")
        case .stopped: return String(localized: "Stopped")
        }
    }

    var stepsWord: String { String(localized: "\(stepCount) steps") }
    var accessibilityText: String { "Max, \(phaseWord), \(stepsWord)" }

    /// The glyph and its one accent, in the menu bar's colors.
    var iconName: String { glyph.icon }
    var accent: Color { glyph.accent }
    private var glyph: (icon: String, accent: Color) {
        switch phase {
        case .starting: return ("hourglass", .blue)
        case .working: return ("bolt", .blue)
        case .asking: return ("bell", .yellow)
        case .done: return ("checkmark.circle", .green)
        case .failed: return ("exclamationmark.triangle", .red)
        case .stopped: return ("stop.circle", .secondary)
        }
    }
}
