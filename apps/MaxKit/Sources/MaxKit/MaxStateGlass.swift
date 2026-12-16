import SwiftUI

/// The soft Liquid Glass dress of an active/inactive state (task 873):
/// status badges and chips on iPhone and Mac, defined once here so one
/// state reads the same on every screen. See `docs/design/color.md`,
/// "Soft active/inactive states".
///
/// An active state is a translucent sage wash (the `statusGreen` token at
/// `activeWashOpacity`) with a delicate specular rim of the same hue,
/// never a harsh solid fill; an inactive state is an airier neutral wash
/// (`textSecondary` at `inactiveWashOpacity`) with a hairline rim. The
/// words keep `textPrimary` while active and `textSecondary` while
/// inactive, both of which clear 4.5:1 on `background` and `surface`
/// (unit-tested), and the dot keeps its full-strength status token so it
/// still clears 3:1 at a glance.
public enum MaxStateGlass {

    /// The active wash: a translucent tint, inside the 12–34% band the
    /// design directive allows, strong enough to read as "on" over both
    /// the light and the dark surface.
    public static let activeWashOpacity: Double = 0.18

    /// The inactive wash: airier than the active one, so "off" recedes.
    public static let inactiveWashOpacity: Double = 0.10

    /// The active rim: the wash hue at a higher strength, drawn as a
    /// 1 pt specular edge instead of a solid border.
    public static let activeRimOpacity: Double = 0.38

    /// The inactive rim: a quiet hairline.
    public static let inactiveRimOpacity: Double = 0.22

    /// The switch track while on: `statusGreen` softened to a translucent
    /// glass wash instead of the loud saturated fill, still dark enough
    /// that the white knob reads on it in both appearances.
    public static let switchTrackOpacity: Double = 0.55

    /// The selected segment's floating pill: a neutral `textPrimary`
    /// wash inside the same 12-34% band, so the chosen segment floats
    /// as tinted glass in the frosted track instead of a flat muted
    /// fill, and the words keep `textPrimary` on it (unit-tested).
    public static let selectionWashOpacity: Double = 0.14

    /// The selection pill's specular rim: the wash hue, stronger.
    public static let selectionRimOpacity: Double = 0.22

    /// The selection pill's motion between segments: a short spring,
    /// skipped while Reduce Motion is on at the call site.
    public static var selectionAnimation: Animation {
        .spring(response: 0.35, dampingFraction: 0.85)
    }

    /// The pure dress of one state, so the tests cover it without a view.
    public struct Style: Equatable, Sendable {
        /// The wash hue and its strength.
        public let wash: MaxTheme.ColorToken
        public let washOpacity: Double
        /// The rim hue and its strength.
        public let rim: MaxTheme.ColorToken
        public let rimOpacity: Double
        /// The words on the wash.
        public let text: MaxTheme.ColorToken
        /// The status dot, at full strength.
        public let dot: MaxTheme.ColorToken
    }

    /// The dress of an active (`true`) or inactive (`false`) state.
    public static func style(active: Bool) -> Style {
        if active {
            return Style(
                wash: .statusGreen, washOpacity: activeWashOpacity,
                rim: .statusGreen, rimOpacity: activeRimOpacity,
                text: .textPrimary, dot: .statusGreen
            )
        }
        return Style(
            wash: .textSecondary, washOpacity: inactiveWashOpacity,
            rim: .textSecondary, rimOpacity: inactiveRimOpacity,
            text: .textSecondary, dot: .textTertiary
        )
    }
}

extension View {

    /// The soft state-glass capsule behind a status badge or chip:
    /// tinted regular glass with a specular rim, or — while Reduce
    /// Transparency or Increase Contrast is on — the same wash and rim
    /// drawn flat over `surface`, so the words keep their contrast
    /// whatever scrolls underneath. A badge is not a button, so the
    /// glass never reacts to touch.
    public func maxStateGlassCapsule(active: Bool) -> some View {
        modifier(MaxStateGlassCapsuleModifier(active: active))
    }

    /// The floating glass selection pill behind the chosen segment of
    /// a segmented control or tab bar (task 873), in `shape`: tinted
    /// regular glass with a specular rim, or — while Reduce
    /// Transparency or Increase Contrast is on — the same wash drawn
    /// flat over `surface` with a soft shadow, so the selected words
    /// keep their contrast. Unselected segments draw nothing and
    /// recede in `textSecondary` at the call site.
    public func maxSegmentSelection<S: InsettableShape>(
        selected: Bool, in shape: S, verticalInset: CGFloat = 0
    ) -> some View {
        modifier(
            MaxSegmentSelectionModifier(
                selected: selected, shape: shape, verticalInset: verticalInset
            )
        )
    }

    /// The capsule form of `maxSegmentSelection(selected:in:)`, for
    /// the pill-shaped segmented bars.
    public func maxSegmentSelection(
        selected: Bool, verticalInset: CGFloat = 0
    ) -> some View {
        maxSegmentSelection(
            selected: selected, in: Capsule(), verticalInset: verticalInset
        )
    }
}

private struct MaxSegmentSelectionModifier<S: InsettableShape>: ViewModifier {
    let selected: Bool
    let shape: S
    let verticalInset: CGFloat

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast

    func body(content: Content) -> some View {
        content.background {
            if selected {
                pill.padding(.vertical, verticalInset)
            }
        }
    }

    @ViewBuilder
    private var pill: some View {
        let wash = MaxTheme.ColorToken.textPrimary.color
            .opacity(MaxStateGlass.selectionWashOpacity)
        let rim = MaxTheme.ColorToken.textPrimary.color
            .opacity(MaxStateGlass.selectionRimOpacity)
        if MaxGlassDecision.usesGlass(
            reduceTransparency: reduceTransparency,
            increaseContrast: colorSchemeContrast == .increased
        ) {
            Color.clear
                .glassEffect(Glass.regular.tint(wash), in: shape)
                .overlay {
                    shape.strokeBorder(rim, lineWidth: 1)
                        .allowsHitTesting(false)
                }
        } else {
            shape
                .fill(MaxTheme.ColorToken.surface.color)
                .overlay { shape.fill(wash) }
                .overlay {
                    shape.strokeBorder(rim, lineWidth: 1)
                        .allowsHitTesting(false)
                }
                .shadow(color: .black.opacity(0.12), radius: 4, y: 1)
        }
    }
}

private struct MaxStateGlassCapsuleModifier: ViewModifier {
    let active: Bool

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast

    func body(content: Content) -> some View {
        let style = MaxStateGlass.style(active: active)
        let wash = style.wash.color.opacity(style.washOpacity)
        if MaxGlassDecision.usesGlass(
            reduceTransparency: reduceTransparency,
            increaseContrast: colorSchemeContrast == .increased
        ) {
            content
                .glassEffect(Glass.regular.tint(wash), in: Capsule())
                .overlay {
                    Capsule()
                        .strokeBorder(
                            style.rim.color.opacity(style.rimOpacity), lineWidth: 1
                        )
                        .allowsHitTesting(false)
                }
        } else {
            content
                .background {
                    Capsule()
                        .fill(MaxTheme.ColorToken.surface.color)
                        .overlay { Capsule().fill(wash) }
                }
                .overlay {
                    Capsule()
                        .strokeBorder(
                            style.rim.color.opacity(style.rimOpacity), lineWidth: 1
                        )
                        .allowsHitTesting(false)
                }
        }
    }
}

/// A status badge: a small full-strength dot, then the words, on the
/// soft state-glass capsule (task 873). The one badge form for
/// Permissions, Vault, Proactive, Schedules and Approvals, so an active
/// grant and an inactive one read the same on iPhone and Mac.
public struct MaxStatusBadge: View {
    private let text: String
    private let active: Bool
    private let dot: MaxTheme.ColorToken?

    /// - Parameters:
    ///   - text: the words, already resolved in the owner's language.
    ///   - active: whether the state is on; chooses the wash, rim and
    ///     word color.
    ///   - dot: the dot's token when it is not the state's own (an amber
    ///     waiting dot on an inactive capsule); `nil` hides the dot.
    public init(
        text: String, active: Bool, dot: MaxTheme.ColorToken? = nil
    ) {
        self.text = text
        self.active = active
        self.dot = dot
    }

    public var body: some View {
        let style = MaxStateGlass.style(active: active)
        HStack(spacing: 6) {
            if let dot {
                Circle()
                    .fill(dot.color)
                    .frame(width: 8, height: 8)
                    .accessibilityHidden(true)
            }
            MaxTheme.verbatim(text, style: .body, color: style.text)
                .lineLimit(1)
                .fixedSize()
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 3)
        .maxStateGlassCapsule(active: active)
    }
}
