import SwiftUI
import MaxKit

/// The bare monochrome icon of a Feed, Ideas or Push row, in the 40 pt
/// row column, with its status dot badged at the glyph's corner.
struct RowIcon: View {

    let icon: MaxIcon
    var ink: MaxTheme.ColorToken = .textPrimary
    var statusDot: MaxTheme.ColorToken? = nil

    var body: some View {
        MaxRowIcon(icon: icon, ink: ink, statusDot: statusDot)
    }
}
