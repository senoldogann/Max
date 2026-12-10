import SwiftUI

/// When the composer offers send instead of the microphone. Pure, so the tests cover it.
public enum ComposerSendRule {

    /// Text sends when it holds at least one character that is not whitespace.
    public static func canSend(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

/// The message composer: a capsule with `plus` on the left, the field, and `mic` or send on the right.
///
/// It holds no networking and no send logic beyond the rule above: the screen owns the text
/// through the binding, and the closures say what the two controls do. While recording, the
/// field shows the partial transcript and stays uneditable, and the mic control stays put
/// instead of switching to send, so tapping it again stops dictation.
public struct Composer: View {

    /// The diameter of the round controls on the right.
    private static let controlSize: CGFloat = 36

    @Environment(\.displayScale) private var displayScale
    @Binding private var text: String
    private let onSend: () -> Void
    private let onMic: () -> Void
    private let onAttach: (() -> Void)?
    private let isRecording: Bool

    /// - Parameters:
    ///   - text: The draft. The screen clears it after a send.
    ///   - onSend: Runs for the send button and for the return key while text is present.
    ///   - onMic: Runs for the microphone button while the field is empty, and while recording.
    ///   - onAttach: The `plus` action. While nil, `plus` is decorative, for previews and screens
    ///     that do not attach files yet.
    ///   - isRecording: Dictation is recording; the mic control stops it instead of starting it.
    public init(
        text: Binding<String>,
        onSend: @escaping () -> Void,
        onMic: @escaping () -> Void,
        onAttach: (() -> Void)?,
        isRecording: Bool
    ) {
        _text = text
        self.onSend = onSend
        self.onMic = onMic
        self.onAttach = onAttach
        self.isRecording = isRecording
    }

    public var body: some View {
        HStack(spacing: 10) {
            attachControl
            TextField(localized("Message"), text: $text,
                prompt: MaxTheme.text(localized("Message"), style: .body, color: .textTertiary),
                axis: .vertical
            )
                .textFieldStyle(.plain)
                .lineLimit(1...5)
                .font(MaxTheme.TextStyle.body.font)
                .foregroundStyle(MaxTheme.TextStyle.body.colorToken.color)
                .onSubmit { send() }
                .disabled(isRecording)
                .accessibilityLabel(Text(localized("Message")))
            trailingControl
        }
        .padding(.leading, MaxTheme.Spacing.screenMargin)
        .padding(.trailing, 6)
        .padding(.vertical, 6)
        .frame(minHeight: Self.controlSize + 12)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule()
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1 / displayScale)
                .allowsHitTesting(false)
        }
    }

    /// Sends only when the draft has content.
    private func send() {
        guard ComposerSendRule.canSend(text) else { return }
        onSend()
    }

    @ViewBuilder
    private var attachControl: some View {
        if let onAttach {
            Button(action: onAttach) {
                icon(.plus, color: MaxTheme.ColorToken.textSecondary.color)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Add an attachment")))
        } else {
            icon(.plus, color: MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
        }
    }

    @ViewBuilder
    private var trailingControl: some View {
        if isRecording {
            Button(action: onMic) {
                icon(.microphone, color: MaxTheme.ColorToken.destructive.color)
                    .frame(width: Self.controlSize, height: Self.controlSize)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Stop dictation")))
        } else if ComposerSendRule.canSend(text) {
            Button { send() } label: {
                icon(.send, color: MaxTheme.ColorToken.userBubble.contrastingColor)
                    .frame(width: Self.controlSize, height: Self.controlSize)
                    .background(MaxTheme.ColorToken.userBubble.color, in: Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Send")))
        } else {
            Button(action: onMic) {
                icon(.microphone, color: MaxTheme.ColorToken.textSecondary.color)
                    .frame(width: Self.controlSize, height: Self.controlSize)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Record a voice message")))
        }
    }

    private func icon(_ icon: MaxIcon, color: Color) -> some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
            .foregroundStyle(color)
    }
}
