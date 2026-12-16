import SwiftUI
/// The share sheet both extensions show (task 444): the owner's words,
public struct ShareSheetView: View {
    @Binding private var note: String
    @Binding private var target: ShareTarget
    private let lines: [String]
    private let problem: String?
    private let isSending: Bool
    private let isReading: Bool
    private let canSend: Bool
    private let onCancel: () -> Void
    private let onSend: () -> Void

    public init(
        note: Binding<String>,
        target: Binding<ShareTarget>,
        lines: [String],
        problem: String?,
        isSending: Bool,
        isReading: Bool,
        canSend: Bool,
        onCancel: @escaping () -> Void,
        onSend: @escaping () -> Void
    ) {
        _note = note
        _target = target
        self.lines = lines
        self.problem = problem
        self.isSending = isSending
        self.isReading = isReading
        self.canSend = canSend
        self.onCancel = onCancel
        self.onSend = onSend
    }

    public var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField(
                        String(localized: "What should Max do with it?", bundle: .module),
                        text: $note, axis: .vertical
                    )
                    .lineLimit(2...6)
                    .accessibilityIdentifier("share.note")
                }
                Section {
                    Picker(
                        String(localized: "Share", bundle: .module),
                        selection: $target
                    ) {
                        Text(String(localized: "New chat", bundle: .module))
                            .tag(ShareTarget.newChat)
                        Text(String(localized: "Current chat", bundle: .module))
                            .tag(ShareTarget.currentChat)
                    }
                    .maxPointerCursor()
                    .labelsHidden()
                    .accessibilityIdentifier("share.target")
                }
                Section {
                    if isReading {
                        ProgressView()
                    } else {
                        ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                            Text(line).lineLimit(2)
                        }
                    }
                }
                if let problem {
                    Section {
                        Text(problem).foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle(String(localized: "Share", bundle: .module))
            #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", bundle: .module), role: .cancel) {
                        onCancel()
                    }
                    .maxPointerCursor()
                    .disabled(isSending)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if isSending {
                        ProgressView()
                    } else {
                        Button(String(localized: "Send", bundle: .module)) { onSend() }
                            .maxPointerCursor()
                            .disabled(!canSend)
                            .accessibilityIdentifier("share.send")
                    }
                }
            }
        }
    }
}
