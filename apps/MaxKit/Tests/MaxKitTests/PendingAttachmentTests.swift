import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest

@testable import MaxKit

/// Task 574 slice 2: the chip state and send rule, the journal's
/// attachment copy (old journals still decode), the route choice,
/// and preparation's refusals. The upload itself is the client's.
final class PendingAttachmentTests: XCTestCase {

    private func chip(_ state: PendingAttachment.State) -> PendingAttachment {
        PendingAttachment(
            id: UUID(), name: "photo.jpg", kind: .image, byteSize: 10, state: state
        )
    }

    func testChipStateHelpers() {
        XCTAssertTrue(chip(.ready).isReady)
        XCTAssertFalse(chip(.ready).blocksSend)
        XCTAssertTrue(chip(.preparing).blocksSend)
        XCTAssertTrue(chip(.uploading(progress: 0.5)).blocksSend)
        XCTAssertTrue(chip(.uploading(progress: 0.5)).isUploading)
        XCTAssertFalse(chip(.ready).isUploading)
        XCTAssertEqual(chip(.failed(message: "No.")).failureMessage, "No.")
        XCTAssertNil(chip(.ready).failureMessage)
    }

    /// Task 803: pictures and video posters draw as tiles, every
    /// other kind (known or not) as one file line.
    func testComposerAttachmentLayout() {
        XCTAssertEqual(ComposerAttachmentLayout.of(.image), .tile)
        XCTAssertEqual(ComposerAttachmentLayout.of(.video), .tile)
        XCTAssertEqual(ComposerAttachmentLayout.of(.pdf), .line)
        XCTAssertEqual(ComposerAttachmentLayout.of(.text), .line)
        XCTAssertEqual(ComposerAttachmentLayout.of(.unknown("zip")), .line)
    }

    func testSendRule() {
        XCTAssertFalse(composerDraftCanSend(text: "", attachments: []))
        XCTAssertFalse(composerDraftCanSend(text: "  \n", attachments: []))
        XCTAssertTrue(composerDraftCanSend(text: "Hi", attachments: []))
        // Attachment-only send: empty text with a ready chip.
        XCTAssertTrue(composerDraftCanSend(text: "", attachments: [chip(.ready)]))
        XCTAssertTrue(composerDraftCanSend(text: "Hi", attachments: [chip(.ready)]))
        // Every chip must be ready, whatever the text says.
        XCTAssertFalse(composerDraftCanSend(text: "Hi", attachments: [chip(.preparing)]))
        XCTAssertFalse(composerDraftCanSend(
            text: "", attachments: [chip(.ready), chip(.uploading(progress: 0.9))]
        ))
        XCTAssertFalse(composerDraftCanSend(
            text: "Hi", attachments: [chip(.failed(message: "No."))]
        ))
    }

    func testOldJournalDecodesWithoutAttachments() throws {
        let id = UUID()
        let json = """
            {"id":"\(id.uuidString)","conversationID":"a","text":"First",\
            "date":0,"spokenLanguage":null,"dictated":false,"phase":"waiting"}
            """
        let post = try JSONDecoder().decode(
            PendingChatSend.self, from: Data(json.utf8)
        )
        XCTAssertEqual(post.id, id)
        XCTAssertNil(post.attachments)
        XCTAssertFalse(post.hasAttachments)
    }

    func testJournalRoundTripsAttachments() throws {
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: Date(timeIntervalSince1970: 1),
            spokenLanguage: nil, dictated: false
        )
        post.attachments = [
            PendingChatAttachment(
                id: "abc", name: "photo.jpg", kind: "image",
                byteSize: 10, width: 100, height: 50
            ),
            PendingChatAttachment(
                id: "def", name: "notes.txt", kind: "text",
                byteSize: 3, width: nil, height: nil
            ),
        ]
        let decoded = try JSONDecoder().decode(
            PendingChatSend.self, from: JSONEncoder().encode(post)
        )
        XCTAssertEqual(decoded, post)
        XCTAssertTrue(decoded.hasAttachments)
    }

    func testAttachmentJournalUsesTypedFileName() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: Date(timeIntervalSince1970: 1),
            spokenLanguage: nil, dictated: false
        )
        post.attachments = [
            PendingChatAttachment(
                id: "abc", name: "photo.jpg", kind: "image",
                byteSize: 10, width: nil, height: nil
            )
        ]
        let store = PendingChatStore(directory: directory)
        try store.save(post)
        // An old build reads only bare UUID names, so it can never
        // post this entry without its files.
        let names = try FileManager.default.contentsOfDirectory(atPath: directory.path)
        XCTAssertEqual(names, ["slash-\(post.id.uuidString).json"])
        XCTAssertEqual(try store.load(), [post])
    }

    func testRepeatsIncludesAttachmentIDs() {
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "Hi", date: .now,
            spokenLanguage: nil, dictated: false
        )
        let attachment = PendingChatAttachment(
            id: "abc", name: "photo.jpg", kind: "image",
            byteSize: 10, width: nil, height: nil
        )
        post.attachments = [attachment]
        XCTAssertTrue(post.repeats(
            conversationID: "a", text: "Hi", slash: nil, attachments: [attachment]
        ))
        XCTAssertFalse(post.repeats(
            conversationID: "a", text: "Hi", slash: nil, attachments: nil
        ))
        XCTAssertFalse(post.repeats(
            conversationID: "a", text: "Hi", slash: nil,
            attachments: [PendingChatAttachment(
                id: "def", name: "photo.jpg", kind: "image",
                byteSize: 10, width: nil, height: nil
            )]
        ))
    }

    func testAttachmentRouteChoice() {
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: .now,
            spokenLanguage: nil, dictated: false
        )
        post.attachments = [
            PendingChatAttachment(
                id: "abc", name: "photo.jpg", kind: "image",
                byteSize: 10, width: nil, height: nil
            )
        ]
        // The POST route needs no queue support and is never legacy.
        XCTAssertEqual(
            pendingChatRoute(
                post, held: [], queueSupported: false, skillsSupported: nil,
                attachmentsSupported: true
            ),
            .attachments
        )
        // Unknown capability holds it; known-absent holds it for review.
        XCTAssertNil(pendingChatRoute(
            post, held: [], queueSupported: true, skillsSupported: nil,
            attachmentsSupported: nil
        ))
        XCTAssertNil(pendingChatRoute(
            post, held: [], queueSupported: true, skillsSupported: nil,
            attachmentsSupported: false
        ))
        // A replay after an ambiguous POST is safe by stable id.
        post.phase = .postedWithID
        XCTAssertEqual(
            pendingChatRoute(
                post, held: [], queueSupported: false, skillsSupported: nil,
                attachmentsSupported: true
            ),
            .attachments
        )
        post.phase = .review
        XCTAssertNil(pendingChatRoute(
            post, held: [], queueSupported: true, skillsSupported: nil,
            attachmentsSupported: true
        ))
        // Attachments never ride a slash send.
        post.phase = .waiting
        post.slash = .literal
        XCTAssertNil(pendingChatRoute(
            post, held: [], queueSupported: true, skillsSupported: true,
            attachmentsSupported: true
        ))
    }

    func testChipJournalAndBubbleCopies() {
        var chip = chip(.ready)
        chip.width = 100
        chip.height = 50
        let journal = PendingChatAttachment(chip)
        XCTAssertEqual(journal.id, chip.id.uuidString.lowercased())
        XCTAssertEqual(journal.kind, "image")
        XCTAssertEqual(journal.width, 100)
        let bubble = ChatAttachment(chip)
        XCTAssertEqual(bubble.id, journal.id)
        XCTAssertEqual(bubble.kind, .image)
        XCTAssertEqual(ChatAttachment(journal), bubble)
        let restored = PendingAttachment(journal)
        XCTAssertEqual(restored.id, chip.id)
        XCTAssertTrue(restored.isReady)
        XCTAssertEqual(restored.width, 100)
    }

    func testPreparationAcceptsTextAndPDF() {
        let limits = AttachmentPreparationLimits.fallback
        let text = prepareAttachment(
            PickedAttachment(name: "notes.md", data: Data("# Hi\n".utf8)), limits: limits
        )
        XCTAssertEqual(try? text.get().kind, .text)
        XCTAssertEqual(try? text.get().contentType, "text/markdown")
        let pdf = prepareAttachment(
            PickedAttachment(name: "report.pdf", data: Data("%PDF-1.7 rest".utf8)),
            limits: limits
        )
        XCTAssertEqual(try? pdf.get().kind, .pdf)
        XCTAssertEqual(try? pdf.get().contentType, "application/pdf")
    }

    func testPreparationRefusals() {
        var limits = AttachmentPreparationLimits.fallback
        limits.pdfMaxBytes = 4
        limits.textMaxBytes = 4
        XCTAssertEqual(
            prepareAttachment(
                PickedAttachment(name: "report.pdf", data: Data("%PDF-1.7".utf8)),
                limits: limits
            ),
            .failure(.tooLarge(limitBytes: 4))
        )
        XCTAssertEqual(
            prepareAttachment(
                PickedAttachment(name: "notes.txt", data: Data("12345".utf8)),
                limits: limits
            ),
            .failure(.tooLarge(limitBytes: 4))
        )
        // A renamed executable is unsupported whatever it is called.
        XCTAssertEqual(
            prepareAttachment(
                PickedAttachment(name: "photo.jpg", data: Data([0x4D, 0x5A, 0x90, 0x00])),
                limits: limits
            ),
            .failure(.unsupported)
        )
        XCTAssertEqual(
            prepareAttachment(
                PickedAttachment(name: "archive.zip", data: Data("hello".utf8)),
                limits: limits
            ),
            .failure(.unsupported)
        )
        // Control characters are not attachable text.
        XCTAssertEqual(
            prepareAttachment(
                PickedAttachment(name: "notes.txt", data: Data([0x61, 0x01, 0x62])),
                limits: limits
            ),
            .failure(.unsupported)
        )
    }

    func testPreparationConvertsImageToJPEG() throws {
        var limits = AttachmentPreparationLimits.fallback
        limits.imageMaxEdgePx = 50
        let png = try XCTUnwrap(Self.pngData(width: 100, height: 40))
        let prepared = try prepareAttachment(
            PickedAttachment(name: "IMG_0001.png", data: png), limits: limits
        ).get()
        XCTAssertEqual(prepared.kind, .image)
        XCTAssertEqual(prepared.name, "IMG_0001.jpg")
        XCTAssertEqual(prepared.contentType, "image/jpeg")
        XCTAssertEqual(prepared.width, 50)
        XCTAssertEqual(prepared.height, 20)
        XCTAssertTrue(prepared.data.starts(with: [0xFF, 0xD8, 0xFF]))
        XCTAssertNotNil(prepared.previewData)
    }

    func testJPEGNameAndKindHint() {
        XCTAssertEqual(jpegName(for: "IMG_0001.HEIC"), "IMG_0001.jpg")
        XCTAssertEqual(jpegName(for: "photo"), "photo.jpg")
        let limits = AttachmentPreparationLimits.fallback
        XCTAssertEqual(attachmentKindHint(name: "a.pdf", limits: limits), .pdf)
        XCTAssertEqual(attachmentKindHint(name: "a.md", limits: limits), .text)
        XCTAssertEqual(attachmentKindHint(name: "a.heic", limits: limits), .image)
        XCTAssertEqual(attachmentKindHint(name: "a.zip", limits: limits), .unknown(""))
    }

    func testFallbackLimitsMatchDesign() {
        let limits = AttachmentPreparationLimits(nil)
        XCTAssertEqual(limits.maxPerMessage, 5)
        XCTAssertEqual(limits.imageMaxEdgePx, 2048)
        XCTAssertEqual(limits.imageMaxBytes, 5 * 1024 * 1024)
        XCTAssertEqual(limits.pdfMaxBytes, 20 * 1024 * 1024)
    }


    func testJournalReferencedUploadsSurviveClearAndHandover() {
        let referenced = chip(.ready)
        let uploading = chip(.uploading(progress: 0.5))
        let failed = chip(.failed(message: "No."))
        let preparing = chip(.preparing)
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: .now,
            spokenLanguage: nil, dictated: false
        )
        post.attachments = [PendingChatAttachment(referenced)]
        var retry = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: .now,
            spokenLanguage: nil, dictated: false
        )
        retry.attachments = [PendingChatAttachment(
            id: failed.engineID.uppercased(), name: "x", kind: "text",
            byteSize: 1, width: nil, height: nil
        )]
        let journal = journalReferencedAttachmentIDs(posts: [post], retryPost: retry)
        XCTAssertEqual(journal, [referenced.engineID, failed.engineID])
        // Ready and uploading unreferenced chips delete; preparing
        // has nothing stored, and journal claims never delete.
        XCTAssertEqual(
            attachmentIDsToDelete(
                chips: [referenced, uploading, failed, preparing],
                journalReferenced: journal
            ),
            [uploading.id]
        )
        // A failed chip deletes on clear too, and a chip the new
        // session already holds is never deleted under it.
        XCTAssertEqual(
            attachmentIDsToDelete(
                chips: [failed, uploading], journalReferenced: [],
                alreadyHeld: [uploading.id]
            ),
            [failed.id]
        )
    }

    func testAttachmentRouteFlushesWithoutQueueAnswer() {
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: .now,
            spokenLanguage: nil, dictated: false
        )
        post.attachments = [PendingChatAttachment(
            id: "abc", name: "photo.jpg", kind: "image",
            byteSize: 10, width: nil, height: nil
        )]
        XCTAssertEqual(
            flushablePendingChatRoute(
                post, held: [], queueSupported: nil, skillsSupported: nil,
                attachmentsSupported: true
            ),
            .attachments
        )
        // A plain post still waits for the queue answer instead of
        // going legacy for want of one.
        let plain = PendingChatSend(
            id: UUID(), conversationID: "a", text: "Hi", date: .now,
            spokenLanguage: nil, dictated: false
        )
        XCTAssertNil(flushablePendingChatRoute(
            plain, held: [], queueSupported: nil, skillsSupported: nil,
            attachmentsSupported: true
        ))
        XCTAssertEqual(
            flushablePendingChatRoute(
                plain, held: [], queueSupported: false, skillsSupported: nil,
                attachmentsSupported: true
            ),
            .legacy
        )
    }

    func testUploadFailureTextMaps413ToSizeLimit() {
        let limits = AttachmentPreparationLimits.fallback
        XCTAssertEqual(
            attachmentUploadFailureText(
                MaxClientError.http(statusCode: 413, body: ""), limits: limits
            ),
            AttachmentPreparationFailure.tooLarge(limitBytes: limits.maxUploadBytes).ownerText
        )
        for status in [429, 507, 500] {
            XCTAssertEqual(
                attachmentUploadFailureText(
                    MaxClientError.http(statusCode: status, body: ""), limits: limits
                ),
                attachmentFailureText()
            )
        }
    }

    func testEditingHoldsSendBackWithChips() {
        XCTAssertTrue(composerDraftCanSend(text: "Hi", attachments: [], editing: true))
        XCTAssertFalse(composerDraftCanSend(
            text: "Hi", attachments: [chip(.ready)], editing: true
        ))
        XCTAssertFalse(composerDraftCanSend(text: "", attachments: [], editing: true))
    }

    func testChipEqualityIgnoresPreviewData() {
        var withPreview = chip(.ready)
        var without = withPreview
        withPreview.previewData = Data([1, 2, 3])
        XCTAssertEqual(withPreview, without)
        without.state = .failed(message: "No.")
        XCTAssertNotEqual(withPreview, without)
    }

    /// A solid PNG of the given size, made with ImageIO like the
    /// preparation code reads it.
    private static func pngData(width: Int, height: Int) -> Data? {
        guard let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        ) else { return nil }
        context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        guard let image = context.makeImage() else { return nil }
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(
            data as CFMutableData, UTType.png.identifier as CFString, 1, nil
        ) else { return nil }
        CGImageDestinationAddImage(destination, image, nil)
        guard CGImageDestinationFinalize(destination) else { return nil }
        return data as Data
    }
}
