import MaxKit
import SwiftUI

/// The live screen's rounded corners while the drawer is open, drawn without clipping it.
///
/// The live screen is never clipped: a clip at its own bounds would slice the tab bar at the
/// bottom, and switching a clip on and off would give the screen a new identity, tearing down
/// and rebuilding the whole tab view on every open and close. Instead the corners outside the
/// rounded shape are painted in the background color, the color the drawer sits on, from the
/// screen's edges (safe area included). The root draws this layer over the scrim and slides it
/// with the screen, so the corners show the drawer's own background, not a dimmed copy of the
/// screen's. The radius animates with the slide; closed it is 0 and nothing is drawn.
struct MainScreenCorners: View {

    let isOpen: Bool
    let offset: CGFloat

    var body: some View {
        ScreenCornerCutout(
            cornerRadius: DrawerLayout.mainScreenCornerRadius(isDrawerOpen: isOpen)
        )
        .fill(MaxTheme.ColorToken.background.color, style: FillStyle(eoFill: true))
        .ignoresSafeArea()
        .offset(x: offset)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The four corners outside a rectangle's rounded shape: the rectangle with the rounded
/// rectangle cut out, filled even-odd. Empty at radius 0. Nonisolated, as `Shape` requires.
nonisolated struct ScreenCornerCutout: Shape {

    var cornerRadius: CGFloat

    var animatableData: CGFloat {
        get { cornerRadius }
        set { cornerRadius = newValue }
    }

    func path(in rect: CGRect) -> Path {
        guard cornerRadius > 0 else { return Path() }
        var path = Path(rect)
        path.addRoundedRect(
            in: rect,
            cornerSize: CGSize(width: cornerRadius, height: cornerRadius),
            style: .continuous
        )
        return path
    }
}
