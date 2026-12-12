import SwiftUI

/// When the composer offers send instead of the microphone. Pure, so the tests cover it.
public enum ComposerSendRule {

    /// Text sends when it holds at least one character that is not whitespace.
    public static func canSend(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

/// The message composer: a capsule with the field, `mic` or send, and stop
/// while Max replies.
///
/// It holds no networking and no send logic beyond the rule above: the screen owns the text
/// through the binding, and the closures say what the controls do. While recording, the
/// field shows the partial transcript and stays uneditable, and the mic control stays put
/// instead of switching to send, so tapping it again stops dictation. While a reply runs
/// and the field is empty, a filled stop circle follows the mic; typed text still sends,
/// and the engine queues it behind the reply.
///
/// The round controls draw at 36 pt inside a 44 pt touch target, so the capsule is 48 pt
/// tall with 2 pt around the targets. It carries the chrome circles' hairline and shadow,
/// so its edge shows on the light background too.
public struct Composer: View {

    /// The diameter of the round controls on the right.
    private static let controlSize: CGFloat = 36

    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    @Binding private var text: String
    private let placeholder: LocalizedStringResource
    private let onSend: () -> Void
    private let onMic: () -> Void
    private let onStop: (() -> Void)?
    private let isRecording: Bool
    /// The screen's focus on the field, when it passed one. The chat uses it
    /// so the Mac number keys answer a question only while the owner is not
    /// typing.
    private let isFocused: FocusState<Bool>.Binding?
    private let focusRequested: Bool
    private let onFocused: () -> Void
    @FocusState private var fieldFocused: Bool

    /// - Parameters:
    ///   - text: The draft. The screen clears it after a send.
    ///   - placeholder: What the empty field says: "Message", or why it is disabled.
    ///   - onSend: Runs for the send button and for the return key while text is present.
    ///   - onMic: Runs for the microphone button while the field is empty, and while recording.
    ///   - onStop: Stops the running reply; nil when nothing runs, which hides the control.
    ///   - isRecording: Dictation is recording; the mic control stops it instead of starting it.
    ///   - focusRequested: The field should take focus, as after an idea was put in the draft.
    ///   - onFocused: Runs once the field took focus for a request, so the request can end.
    ///   - isFocused: The screen's focus state for the field; nil when it needs none.
    public init(
        text: Binding<String>,
        placeholder: LocalizedStringResource,
        onSend: @escaping () -> Void,
        onMic: @escaping () -> Void,
        onStop: (() -> Void)?,
        isRecording: Bool,
        focusRequested: Bool = false,
        onFocused: @escaping () -> Void = {},
        isFocused: FocusState<Bool>.Binding? = nil
    ) {
        _text = text
        self.placeholder = placeholder
        self.onSend = onSend
        self.onMic = onMic
        self.onStop = onStop
        self.isRecording = isRecording
        self.isFocused = isFocused
        self.focusRequested = focusRequested
        self.onFocused = onFocused
    }

    public var body: some View {
        HStack(spacing: 6) {
            focusedField
            trailingControls
        }
        .padding(.leading, MaxTheme.Spacing.screenMargin)
        .padding(.trailing, 2)
        .padding(.vertical, 2)
        .frame(minHeight: MaxTheme.Spacing.minTouchTarget + 4)
        .maxRaisedSurface(Capsule(), fill: .surface, border: .separator)
        .onAppear { takeFocusIfRequested() }
        .onChange(of: focusRequested) { takeFocusIfRequested() }
    }

    /// Focuses the field when asked to. A field that just appeared, as on a
    /// switch to the chat, takes focus on the next main-actor turn.
    private func takeFocusIfRequested() {
        guard focusRequested else { return }
        Task { @MainActor in
            if let isFocused {
                isFocused.wrappedValue = true
            } else {
                fieldFocused = true
            }
            onFocused()
        }
    }

    /// The field, wired to the screen's focus when it passed one, and to the
    /// composer's own focus otherwise so a focus request still lands without
    /// a screen binding.
    @ViewBuilder
    private var focusedField: some View {
        if let isFocused {
            field.focused(isFocused)
        } else {
            field.focused($fieldFocused)
        }
    }

    private var field: some View {
        TextField(localized("Message"), text: $text,
            prompt: MaxTheme.text(placeholder, style: .body, color: .textTertiary),
            axis: .vertical
        )
            .textFieldStyle(.plain)
            .lineLimit(1...5)
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.TextStyle.body.colorToken.color)
            .onSubmit { send() }
            .disabled(isRecording)
            .accessibilityLabel(Text(localized("Message")))
    }

    /// Sends only when the draft has content.
    private func send() {
        guard ComposerSendRule.canSend(text) else { return }
        onSend()
    }

    @ViewBuilder
    private var trailingControls: some View {
        if isRecording {
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.destructive.color))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Stop dictation")))
        } else if ComposerSendRule.canSend(text) {
            Button { send() } label: {
                target(
                    icon(.send, color: Color(pair: appearance.tokens.onAccent))
                        .frame(width: Self.controlSize, height: Self.controlSize)
                        .background(Color(pair: appearance.tokens.accent), in: Circle())
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Send")))
        } else {
            HStack(spacing: 0) {
                Button(action: onMic) {
                    target(icon(.microphone, color: MaxTheme.ColorToken.textSecondary.color))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(localized("Record a voice message")))
                if let onStop {
                    stopButton(onStop)
                }
            }
        }
    }

    /// A filled circle in the chat accent with a small rounded square: stop.
    private func stopButton(_ onStop: @escaping () -> Void) -> some View {
        Button(action: onStop) {
            target(
                RoundedRectangle(cornerRadius: 2, style: .continuous)
                    .fill(Color(pair: appearance.tokens.onAccent))
                    .frame(width: 12, height: 12)
                    .frame(width: Self.controlSize, height: Self.controlSize)
                    .background(Color(pair: appearance.tokens.accent), in: Circle())
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(localized("Stop the reply")))
    }

    /// A control's 44 pt touch target around its smaller drawing.
    private func target(_ content: some View) -> some View {
        content
            .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Circle())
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
