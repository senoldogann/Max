import AppKit
import MaxKit
import SwiftUI

/// The inspector's resize handle (task 797): a slim grip on the
/// panel's leading edge. Dragging it widens or narrows the panel, a
/// double click returns it to the default width, and VoiceOver
/// adjusts it in steps; every path lands on the one clamp in
/// `clampedInspectorWidth`, and the root stores the result per window.
/// The panel's own surface is untouched, so the glass look is the
/// same at every width and the segments simply reflow.
struct MacInspectorResizeHandle: View {
    /// The stored width this window remembers; the drag writes the
    /// clamped width here as it moves.
    @Binding var width: Double
    /// The width on screen now, which a narrow window may have
    /// clamped below the stored one: the drag and the accessibility
    /// adjustment start from what the owner sees, never from a hidden
    /// stored value.
    let displayedWidth: Double
    let windowWidth: CGFloat
    let overlays: Bool

    @State private var dragStartWidth: Double?
    @State private var isHovering = false

    var body: some View {
        Capsule()
            .fill(
                MaxTheme.ColorToken.textSecondary.color
                    .opacity(isHovering || dragStartWidth != nil ? 0.55 : 0.28)
            )
            .frame(width: 4, height: 36)
            .frame(width: 12)
            .frame(maxHeight: .infinity)
            .contentShape(Rectangle())
            .onHover { hovering in
                guard hovering != isHovering else { return }
                isHovering = hovering
                if hovering {
                    NSCursor.resizeLeftRight.push()
                } else {
                    NSCursor.pop()
                }
            }
            .onDisappear {
                if isHovering {
                    NSCursor.pop()
                    isHovering = false
                }
                dragStartWidth = nil
            }
            .gesture(drag)
            .simultaneousGesture(
                TapGesture(count: 2).onEnded {
                    dragStartWidth = nil
                    withAnimation(.easeOut(duration: 0.2)) {
                        width = MacInspectorWidth.defaultWidth
                    }
                }
            )
            .help(Text("Drag to resize the panel"))
            .accessibilityElement()
            .accessibilityLabel(Text("Inspector width"))
            .accessibilityValue(Text(verbatim: "\(Int(displayedWidth.rounded()))"))
            .accessibilityIdentifier("inspector-resize-handle")
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment:
                    adjust(by: MacInspectorWidth.adjustmentStep)
                case .decrement:
                    adjust(by: -MacInspectorWidth.adjustmentStep)
                @unknown default:
                    break
                }
            }
    }

    /// Dragging left widens the panel, right narrows it. The gesture
    /// reads in the window's coordinates, so the handle moving under
    /// the pointer never feeds back into the translation.
    private var drag: some Gesture {
        DragGesture(minimumDistance: 0, coordinateSpace: .global)
            .onChanged { value in
                let start = dragStartWidth ?? displayedWidth
                dragStartWidth = start
                // A click that never travels must not rewrite the
                // stored width with this window's clamped one; the
                // first points of travel are the click's, not a drag.
                let travel = value.translation.width
                guard abs(travel) >= 3 else { return }
                NSCursor.resizeLeftRight.set()
                width = clamped(start - (travel - (travel > 0 ? 3 : -3)))
            }
            .onEnded { _ in dragStartWidth = nil }
    }

    private func adjust(by step: Double) {
        width = clamped(displayedWidth + step)
    }

    private func clamped(_ proposed: Double) -> Double {
        clampedInspectorWidth(
            proposed, windowWidth: Double(windowWidth),
            railWidth: Double(MaxTheme.Spacing.railWidth) + 1, overlays: overlays
        )
    }
}
