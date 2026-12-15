import Foundation
#if canImport(UIKit)
    import UIKit
#elseif canImport(AppKit)
    import AppKit
#endif

/// Puts one text on the system clipboard: the pasted text a reply's Copy
/// actions promise. The thin platform edge; the words come from the pure
/// helpers and the bubble's spoken text.
func copyToClipboard(_ text: String) {
    #if canImport(UIKit)
        UIPasteboard.general.string = text
    #elseif canImport(AppKit)
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        pasteboard.setString(text, forType: .string)
    #endif
}

/// Puts one picture's bytes on the system clipboard as an image, for a
/// bubble picture's Copy (task 623). Bytes that are not an image copy
/// nothing.
func copyImageToClipboard(_ data: Data) {
    #if canImport(UIKit)
        guard let image = UIImage(data: data) else { return }
        UIPasteboard.general.image = image
    #elseif canImport(AppKit)
        guard let image = NSImage(data: data) else { return }
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        pasteboard.writeObjects([image])
    #endif
}
