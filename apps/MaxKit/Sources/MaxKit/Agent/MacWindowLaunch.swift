#if os(macOS)
import Carbon

/// Only macOS's explicit login-item launch event suppresses the initial window.
public enum MacWindowLaunch {
    public static func showsMainWindow(eventID: AEEventID?, launchOption: OSType?) -> Bool {
        eventID != kAEOpenApplication || launchOption != keyAELaunchedAsLogInItem
    }
}
#endif
