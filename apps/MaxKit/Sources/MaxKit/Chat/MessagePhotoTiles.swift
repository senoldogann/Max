import SwiftUI

/// The owner's sent photos as their own small rounded tiles above
/// the text bubble (task 903), like Messages: aligned to the owner's
/// side, never inside the coloured bubble, and alone when the
/// message has no text. Stored photos draw through
/// `ChatMessagePictures`; a just-sent photo the sync has not mapped
/// yet draws through `MessageAttachments`, at the same small bounds
/// (`ChatPictureFrame.sentPhoto`), so the tile does not move when
/// the sync lands. Several photos wrap side by side in the flow;
/// a tap still opens the full viewer.
struct MessagePhotoTiles: View {
    let pictures: [ChatPicture]
    let photoAttachments: [ChatAttachment]
    let pictureLoader: ChatPictureLoader?
    let attachmentLoader: AttachmentLoader?

    var body: some View {
        VStack(alignment: .trailing, spacing: 6) {
            if !pictures.isEmpty {
                ChatMessagePictures(pictures: pictures, role: .owner, loader: pictureLoader)
            }
            if !photoAttachments.isEmpty {
                MessageAttachments(attachments: photoAttachments, loader: attachmentLoader)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-message-photo-tiles")
    }
}

extension MessageBubble {
    /// The owner's sent photos, drawn as tiles above the bubble
    /// (task 903): a just-sent photo the sync has not mapped yet
    /// among the attachments; the stored ones are `message.pictures`.
    var photoAttachments: [ChatAttachment] {
        layout.photoPlacement == .ownTilesAboveText
            ? attachmentsBesidePictures(message).filter { $0.kind == .image } : []
    }

    var hasPhotoTiles: Bool {
        layout.photoPlacement == .ownTilesAboveText
            && (!message.pictures.isEmpty || !photoAttachments.isEmpty)
    }

    /// The attachments that stay in the text block: everything but
    /// the owner's photos, which are tiles above it.
    var bubbleAttachments: [ChatAttachment] {
        layout.photoPlacement == .ownTilesAboveText
            ? attachmentsBesidePictures(message).filter { $0.kind != .image }
            : attachmentsBesidePictures(message)
    }
    /// The photo tiles in the owner's lane, above the text block.
    /// A photo-only message has no bubble for the owner's actions
    /// to sit beside; they overlay the tiles instead.
    var photoTilesLane: some View {
        // The full column, not the bubble lane's 88%: two 160 pt
        // tiles side by side need it on an iPhone (task 903).
        ChatBubbleLane(trailing: true, fullWidth: true) {
            MessagePhotoTiles(
                pictures: message.pictures,
                photoAttachments: photoAttachments,
                pictureLoader: pictureLoader,
                attachmentLoader: attachmentLoader
            )
            .overlay(alignment: .topLeading) {
                if !hasTextBlock { ownerActionsView }
            }
        }
    }
}
