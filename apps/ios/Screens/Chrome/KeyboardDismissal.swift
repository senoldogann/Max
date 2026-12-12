import UIKit

/// Gives the keyboard back before a view that holds the first responder is hidden.
///
/// A `@FocusState` cleared while its field is hidden in the same update does not resign,
/// so a covered field kept the keyboard over the drawer (task 301). The view that hides
/// the field resigns it first, through the responder chain, wherever the focus sits.
enum KeyboardDismissal {

    /// Ends editing for the current first responder, which closes the keyboard.
    static func resignFirstResponder() {
        UIApplication.shared.sendAction(
            #selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil
        )
    }
}
