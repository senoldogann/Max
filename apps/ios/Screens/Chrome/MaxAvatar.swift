import SwiftUI
import UIKit
import MaxKit

/// Max's avatar: the brand image when the bundle has it, a token-only circle when it does not.
///
/// The image is `assets/brand/avatar/max-avatar-1024.png`, copied into the app bundle by
/// `apps/project.yml`. The animated avatar comes later.
struct MaxAvatar: View {

    var size: CGFloat = MaxTheme.Spacing.avatarSize

    var body: some View {
        content
            .frame(width: size, height: size)
            .clipShape(Circle())
            .accessibilityLabel("Max")
    }

    @ViewBuilder
    private var content: some View {
        if let image = UIImage(named: "max-avatar-1024") {
            Image(uiImage: image)
                .resizable()
                .scaledToFill()
        } else {
            Circle()
                .fill(MaxTheme.ColorToken.surfaceMuted.color)
                .overlay {
                    MaxTheme.text("Max", style: .profileName)
                }
        }
    }
}
