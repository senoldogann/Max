import SwiftUI

/// A status at the end of a settings row: the shared soft state-glass
/// badge (`MaxStatusBadge`, task 873) — a sage wash while the grant is
/// active, an airy neutral wash while it is not, the dot at full
/// strength. The grants in Settings and the welcome window's rows use
/// it, so one state reads the same everywhere.
public struct PermissionStatusLabel: View {
    private let presentation: PermissionStatusPresentation

    public init(presentation: PermissionStatusPresentation) {
        self.presentation = presentation
    }

    public var body: some View {
        MaxStatusBadge(
            text: presentation.text,
            active: presentation.dot == .statusGreen,
            dot: presentation.dot
        )
    }
}
