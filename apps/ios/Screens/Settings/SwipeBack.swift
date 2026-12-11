import SwiftUI
import UIKit

extension View {
    /// Keeps the swipe back working in the navigation stack this view is the root of, while
    /// that stack hides its navigation bar.
    ///
    /// UIKit refuses both back swipes, from the edge and across the content, when the bar is
    /// hidden. Place this on the root page only: the root lives as long as the stack, so the
    /// gestures' weak delegate never goes away while a page is pushed.
    func keepsSwipeBack() -> some View {
        background { SwipeBack().frame(width: 0, height: 0) }
    }
}

private struct SwipeBack: UIViewControllerRepresentable {

    func makeUIViewController(context: Context) -> Controller {
        Controller()
    }

    func updateUIViewController(_ controller: Controller, context: Context) {}

    final class Controller: UIViewController, UIGestureRecognizerDelegate {

        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            navigationController?.interactivePopGestureRecognizer?.delegate = self
            navigationController?.interactiveContentPopGestureRecognizer?.delegate = self
        }

        /// Only a pushed page can go back; on the root a back swipe would stall the stack.
        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            (navigationController?.viewControllers.count ?? 0) > 1
        }
    }
}
