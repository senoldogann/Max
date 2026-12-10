import SwiftUI
import MaxKit

/// A full-width row divider in the `separator` token.
struct RowDivider: View {
    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1)
            .accessibilityHidden(true)
    }
}
