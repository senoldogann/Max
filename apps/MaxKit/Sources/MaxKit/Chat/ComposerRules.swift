import Foundation

/// When the composer offers send instead of the microphone. Pure, so the tests cover it.
public enum ComposerSendRule {
    /// Text sends when it holds at least one character that is not whitespace.
    public static func canSend(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// With attachments, send is offered when the text is not blank or at
    /// least one attachment is ready, and never while a chip is still
    /// preparing, uploading or failed: a message never goes without its
    /// file, and a failed chip is retried or removed first.
    public static func canSend(
        text: String, readyAttachments: Int, blockingAttachments: Int
    ) -> Bool {
        blockingAttachments == 0 && (canSend(text) || readyAttachments > 0)
    }
}

/// What the composer's plus menu asks the screen to present; the Mac
/// menu offers only the file (docs/composer-attachments.md, decided 1).
public enum AttachAction: Sendable {
    case takePhoto
    case choosePhotoOrVideo
    case chooseFile
}
