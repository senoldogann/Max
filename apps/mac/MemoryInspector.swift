import MaxKit
import SwiftUI

struct MemoryInspector: View {
    let client: MaxClient
    @State private var selectedFile: MemoryDocumentFile?

    var body: some View {
        List {
            Section("Soul and Memory") {
                ForEach(MemoryDocumentFile.allCases) { file in
                    Button {
                        selectedFile = file
                    } label: {
                        Label(file.title, systemImage: "doc.text")
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .sheet(item: $selectedFile) { file in
            MemoryDocumentSheet(file: file, client: client)
        }
    }
}
