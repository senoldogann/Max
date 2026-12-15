import Foundation

/// The attachments a bubble draws through `MessageAttachments`: every
/// one its pictures do not already draw. A stored image shows once, as
/// its picture (task 623); videos, files and a just-sent photo the
/// sync has not mapped yet keep the attachment view (task 574). Found
/// at the merge of the two, which drew a stored image twice.
func attachmentsBesidePictures(_ message: ChatMessage) -> [ChatAttachment] {
    let pictureIDs = Set(message.pictures.map(\.id))
    return message.attachments.filter { !pictureIDs.contains($0.id) }
}
