import MaxKit
import SwiftUI
import UIKit

/// Applies the owner's appearance choice to the window itself (task 217).
///
/// The root used `preferredColorScheme`, which reaches the window but not a
/// sheet that is already presented: a sheet keeps the scheme it was presented
/// with, so once the owner pinned Light or Dark the open Settings sheet stopped
/// following, and `.preferredColorScheme(nil)` on presented content often does
/// not hand it back to the system. The window's own style override changes the
/// traits of everything in that window, the open sheet included, and
/// `.unspecified` is exactly what "System" means.
struct WindowAppearance: UIViewRepresentable {
    let choice: AppearanceChoice

    func makeUIView(context: Context) -> AppearanceProbe {
        AppearanceProbe()
    }

    func updateUIView(_ probe: AppearanceProbe, context: Context) {
        probe.choice = choice
        probe.apply()
    }
}

/// A clear, untouchable view that keeps its window's style in step with the choice.
final class AppearanceProbe: UIView {
    var choice: AppearanceChoice = .system

    override func didMoveToWindow() {
        super.didMoveToWindow()
        // The probe joins the window after its first update, so the style is
        // applied here as well as on every later change.
        apply()
    }

    func apply() {
        window?.overrideUserInterfaceStyle = userInterfaceStyle(for: choice)
    }
}

/// The interface style a choice pins, or `.unspecified` for System.
func userInterfaceStyle(for choice: AppearanceChoice) -> UIUserInterfaceStyle {
    switch choice {
    case .system: return .unspecified
    case .light: return .light
    case .dark: return .dark
    }
}
