import Foundation

/// Static sample content for the iOS screen that has no real data yet:
/// Library. Nothing here touches the network or the engine models.
enum SampleData {

    struct FileItem: Identifiable, Sendable {
        let id = UUID()
        let name: String
        let kind: String
    }

    // MARK: - Library

    static let files: [FileItem] = [
        FileItem(name: "Acme invoice, November", kind: "PDF · 240 KB"),
        FileItem(name: "Weekly review", kind: "Markdown · 6 KB"),
        FileItem(name: "Trip to Lisbon", kind: "Folder"),
        FileItem(name: "Voice note, Monday", kind: "Audio · 1:12"),
    ]

    static let media: [FileItem] = [
        FileItem(name: "Dashboard screenshot", kind: "Image · 1280 × 800"),
        FileItem(name: "Kitchen plan", kind: "Image · 2048 × 1536"),
    ]
}
