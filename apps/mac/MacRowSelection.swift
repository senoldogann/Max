import MaxKit
import SwiftUI

extension View {
    /// The quiet selection of `docs/design.md`: a `surfaceMuted` rounded
    /// fill behind the row, never the accent.
    func macRowSelection(_ isSelected: Bool) -> some View {
        background {
            if isSelected {
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
            }
        }
    }
}
