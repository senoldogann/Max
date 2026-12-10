import MaxKit
import SwiftUI

/// The Mac sheet around the shared Soul and Memory editor: only the
/// sheet's size is Mac chrome; the session and editor body live in
/// MaxKit, shared with the iOS profile segment.
struct MemoryDocumentSheet: View {
    @Environment(\.dismiss) private var dismiss
    @State private var session: MemoryDocumentSession

    init(file: MemoryDocumentFile, client: MaxClient) {
        _session = State(initialValue: MemoryDocumentSession(file: file, client: client))
    }

    var body: some View {
        MemoryDocumentEditor(session: session) { dismiss() }
            .frame(minWidth: 480, idealWidth: 620, minHeight: 420, idealHeight: 520)
    }
}
