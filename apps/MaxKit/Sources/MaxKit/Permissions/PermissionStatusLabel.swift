import SwiftUI

/// A status at the end of a settings row: an 8 pt dot in the status color,
/// then the words in `textSecondary`. The grants in Settings and the
/// welcome window's rows use it, so one state reads the same everywhere.
public struct PermissionStatusLabel: View {
    private let presentation: PermissionStatusPresentation

    public init(presentation: PermissionStatusPresentation) {
        self.presentation = presentation
    }

    public var body: some View {
        HStack(spacing: 6) {
            if let dot = presentation.dot {
                Circle()
                    .fill(dot.color)
                    .frame(width: 8, height: 8)
                    .accessibilityHidden(true)
            }
            MaxTheme.verbatim(presentation.text, style: .body, color: .textSecondary)
                .lineLimit(1)
                .fixedSize()
        }
    }
}
