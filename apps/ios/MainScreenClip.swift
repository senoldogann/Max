import MaxKit
import SwiftUI

/// Rounds the live screen while the drawer is open. Closed, the screen is left alone:
/// a clip at its own bounds would slice the tab bar at the bottom.
struct MainScreenClip: ViewModifier {

    let isOpen: Bool

    func body(content: Content) -> some View {
        if isOpen {
            content.clipShape(
                RoundedRectangle(
                    cornerRadius: DrawerLayout.mainScreenCornerRadius(isDrawerOpen: isOpen),
                    style: .continuous
                )
            )
        } else {
            content
        }
    }
}
