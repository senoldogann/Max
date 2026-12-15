import SwiftUI

/// When the composer offers send instead of the microphone. Pure, so the tests cover it.
public enum ComposerSendRule {

    /// Text sends when it holds at least one character that is not whitespace.
    public static func canSend(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

/// The message composer: one raised surface with the field, `mic` or send, and stop
/// while Max replies. It is a capsule while the draft is one line, and grows into a
/// rounded rectangle with the same corners up to five lines.
///
/// It holds no networking and no send logic beyond the rule above: the screen owns the text
/// through the binding, and the closures say what the controls do. While recording, the
/// field shows the partial transcript and stays uneditable, and the mic control stays put
/// instead of switching to send, so tapping it again stops dictation. While dictation starts,
/// downloads or finishes, the mic control takes no tap and shows why: progress while it works
/// and one full still ring once the words settle, with the phase named to VoiceOver. While a
/// reply runs and the field is empty, a filled stop circle follows the mic, or the spinner in
/// its place; typed text still sends, and the engine queues it behind the reply.
///
/// The round controls draw at 36 pt inside a 44 pt touch target, so one line is 48 pt
/// tall with 2 pt around the targets. It carries the chrome circles' hairline and shadow,
/// so its edge shows on the light background too. On the Mac it is the floating
/// 64 pt pill of `docs/mac-design.md` instead: the same `surface` and hairline, the
/// softer pill shadow, and the chat text at `macChatBody`.
///
/// While the drawer covers the composer, the field leaves the accessibility tree
/// and gives up the keyboard, so VoiceOver stays in the drawer (task 301).
public struct Composer: View {

    /// The diameter of the round controls on the right.
    private static let controlSize: CGFloat = 36

    /// The composer's height while the draft is one line: a touch target with 2 pt above
    /// and below it, or the Mac pill's 64 pt token.
    private static var oneLineHeight: CGFloat {
        #if os(macOS)
            MaxTheme.Spacing.composerHeight
        #else
            MaxTheme.Spacing.minTouchTarget + 4
        #endif
    }

    /// The room above and below the controls: what centers the 44 pt touch
    /// target in the one-line height.
    private static var verticalPadding: CGFloat {
        (oneLineHeight - MaxTheme.Spacing.minTouchTarget) / 2
    }

    /// The room after the trailing controls: 2 pt on iOS, and on the Mac
    /// the same inset the pill's height leaves above them, so the round
    /// send and mic sit concentrically in the pill's end.
    private static var trailingPadding: CGFloat {
        #if os(macOS)
            verticalPadding
        #else
            2
        #endif
    }

    /// The field's text style: `macChatBody` on the Mac, `body` on iOS.
    private static var fieldTextStyle: MaxTheme.TextStyle {
        #if os(macOS)
            .macChatBody
        #else
            .body
        #endif
    }

    /// The surface's corners: half the one-line height, so one line draws as a capsule.
    /// They stay this size as the draft grows. A capsule's corners grow with its height,
    /// and at four lines they cut the first and the last line off the surface.
    private static let cornerRadius: CGFloat = oneLineHeight / 2

    /// The room above and below the draft's text. With one line of body text the field
    /// is as tall as a touch target, so the first line keeps its place as lines are added
    /// and a long draft never touches the surface's top or bottom edge.
    private static let fieldVerticalPadding: CGFloat = 11

    /// The surface shadow: the chrome circles' on iOS, the floating
    /// pills' softer one on the Mac.
    private static var shadowOpacity: Double {
        #if os(macOS)
            MaxTheme.Shadow.pillOpacity
        #else
            MaxTheme.Shadow.circleOpacity
        #endif
    }

    private static var shadowRadius: CGFloat {
        #if os(macOS)
            MaxTheme.Shadow.pillRadius
        #else
            MaxTheme.Shadow.circleRadius
        #endif
    }

    private static var shadowY: CGFloat {
        #if os(macOS)
            MaxTheme.Shadow.pillY
        #else
            MaxTheme.Shadow.circleY
        #endif
    }

    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    @Binding private var text: String
    private let placeholder: LocalizedStringResource
    /// The placeholder's color: `textTertiary` for a plain "Message", but
    /// `textSecondary` when the placeholder is a notice the owner must
    /// read, such as why the composer is offline (task 668).
    private let placeholderColor: MaxTheme.ColorToken
    private let onSend: () -> Void
    private let onMic: () -> Void
    private let onStop: (() -> Void)?
    private let dictation: DictationState
    /// The open drawer covers the composer: it hides from VoiceOver and
    /// takes no focus.
    private let coveredByDrawer: Bool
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
    ///   - placeholderColor: `textSecondary` when that placeholder is a
    ///     notice to read, not a hint; `textTertiary` otherwise.
    ///   - onSend: Runs for the send button and for the return key while text is present.
    ///   - onMic: Runs for the microphone button while the field is empty, and while recording.
    ///   - onStop: Stops the running reply; nil when nothing runs, which hides the control.
    ///   - dictation: Where dictation stands. While it records, the mic control stops it;
    ///     while it starts, downloads or finishes, the mic takes no tap. The field is
    ///     uneditable while it records or finishes.
    ///   - coveredByDrawer: The open drawer covers the composer, so it takes no focus.
    ///   - focusRequested: The field should take focus, as after an idea was put in the draft.
    ///   - onFocused: Runs once the field took focus for a request, so the request can end.
    ///   - isFocused: The screen's focus state for the field; nil when it needs none.
    public init(
        text: Binding<String>,
        placeholder: LocalizedStringResource,
        placeholderColor: MaxTheme.ColorToken = .textTertiary,
        onSend: @escaping () -> Void,
        onMic: @escaping () -> Void,
        onStop: (() -> Void)?,
        dictation: DictationState,
        coveredByDrawer: Bool,
        focusRequested: Bool = false,
        onFocused: @escaping () -> Void = {},
        isFocused: FocusState<Bool>.Binding? = nil
    ) {
        _text = text
        self.placeholder = placeholder
        self.placeholderColor = placeholderColor
        self.onSend = onSend
        self.onMic = onMic
        self.onStop = onStop
        self.dictation = dictation
        self.coveredByDrawer = coveredByDrawer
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
        .padding(.trailing, Self.trailingPadding)
        .padding(.vertical, Self.verticalPadding)
        .frame(minHeight: Self.oneLineHeight)
        .maxRaisedSurface(
            RoundedRectangle(cornerRadius: Self.cornerRadius, style: .continuous),
            fill: .surface, border: .separator,
            shadowOpacity: Self.shadowOpacity,
            shadowRadius: Self.shadowRadius,
            shadowY: Self.shadowY
        )
        .onAppear { takeFocusIfRequested() }
        .onChange(of: focusRequested) { takeFocusIfRequested() }
        .onChange(of: coveredByDrawer) { _, covered in
            // A covered field gives the keyboard back, so it leaves the tree with
            // the rest of the screen behind the drawer. This alone did not close
            // the keyboard: a focus set while the field is being hidden is
            // dropped, so the drawer also resigns it before it opens.
            guard !DrawerCoveredControl.keepsComposerFocus(drawerOpen: covered) else { return }
            if let isFocused {
                isFocused.wrappedValue = false
            } else {
                fieldFocused = false
            }
        }
        .allowsHitTesting(!coveredByDrawer)
    }

    /// Focuses the field when asked to. A field that just appeared, as on a
    /// switch to the chat, takes focus on the next main-actor turn.
    private func takeFocusIfRequested() {
        guard focusRequested,
            DrawerCoveredControl.keepsComposerFocus(drawerOpen: coveredByDrawer)
        else { return }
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
        TextField(localized("Message", table: "Shared"), text: $text,
            prompt: MaxTheme.text(placeholder, style: Self.fieldTextStyle, color: placeholderColor),
            axis: .vertical
        )
            .textFieldStyle(.plain)
            // An empty field shows only its placeholder, on one line: the
            // capsule stays one line tall, and a long offline placeholder
            // measured at the zero width a window takes its minimum size
            // from cannot wrap into five lines and push the composer below
            // the window (task 570, PR #432). A draft still grows to five.
            .lineLimit(text.isEmpty ? 1...1 : 1...5)
            .font(Self.fieldTextStyle.font)
            .foregroundStyle(Self.fieldTextStyle.colorToken.color)
            .onSubmit { send() }
            // A covered field is disabled as well as hidden: SwiftUI resigns
            // the keyboard of a disabled field, and a field that is only
            // hidden in the same update kept the keyboard up.
            .disabled(isRecording || coveredByDrawer)
            .accessibilityLabel(Text(localized("Message", table: "Shared")))
            // The field is hidden on its own, not only with the capsule around it:
            // a first-responder field kept its element under a hidden container.
            .accessibilityHidden(coveredByDrawer)
            .accessibilityIdentifier("chat-composer-field")
            .padding(.vertical, Self.fieldVerticalPadding)
    }

    /// Dictation holds the field: recording, or finalizing the last words.
    private var isRecording: Bool {
        dictation == .recording || dictation == .finishing
    }

    /// The mic control's look for the dictation state the screen passed.
    private var micLook: ComposerMicLook { .of(dictation) }

    /// Sends only when the draft has content.
    private func send() {
        guard ComposerSendRule.canSend(text) else { return }
        onSend()
    }

    /// The controls on the right, in the order the pure rule gives them.
    private var trailingControls: some View {
        HStack(spacing: 0) {
            ForEach(
                ComposerTrailing.controls(
                    dictation: dictation,
                    canSend: ComposerSendRule.canSend(text),
                    canStopReply: onStop != nil
                ),
                id: \.self
            ) { control in
                trailingControl(control)
            }
        }
    }

    @ViewBuilder
    private func trailingControl(_ control: ComposerTrailing) -> some View {
        switch control {
        case .stopDictation:
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.destructive.color))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Stop dictation", table: "Chat")))
            .accessibilityIdentifier("chat-composer-stop")
        case let .waiting(wait):
            waitingControl(wait)
        case .send:
            Button { send() } label: {
                target(
                    icon(.send, color: Color(pair: appearance.tokens.onAccent))
                        .frame(width: Self.controlSize, height: Self.controlSize)
                        .background(Color(pair: appearance.tokens.accent), in: Circle())
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Send", table: "Shared")))
            .accessibilityIdentifier("chat-composer-send")
        case .record:
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.textSecondary.color))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Record a voice message", table: "Chat")))
            .accessibilityIdentifier("chat-composer-record")
        case .stopReply:
            if let onStop {
                stopButton(onStop)
            }
        }
    }

    /// The mic's place while a start, a download or a finish takes no tap. It keeps the 36 pt
    /// control and the 44 pt target in the same slot, so the row does not move between phases.
    private func waitingControl(_ wait: ComposerMicLook.Wait) -> some View {
        Button(action: {}) {
            target(waitingGlyph(wait))
        }
        .buttonStyle(.plain)
        .disabled(!micLook.acceptsTap)
        .accessibilityLabel(Text(wait.label))
        .accessibilityIdentifier(wait.identifier)
    }

    /// Progress while dictation starts or downloads its model, and one full still ring while
    /// the last words finalize: the two looks differ without words. Reduce Motion holds the
    /// spinner still as the system draws it.
    @ViewBuilder
    private func waitingGlyph(_ wait: ComposerMicLook.Wait) -> some View {
        switch wait {
        case .starting, .downloading:
            ProgressView()
                .progressViewStyle(.circular)
                .controlSize(.small)
                .tint(MaxTheme.ColorToken.textTertiary.color)
                .frame(width: Self.controlSize, height: Self.controlSize)
                .accessibilityHidden(true)
        case .finishing:
            icon(.microphone, color: MaxTheme.ColorToken.textTertiary.color)
                .frame(width: Self.controlSize, height: Self.controlSize)
                .overlay {
                    Circle().strokeBorder(
                        MaxTheme.ColorToken.textTertiary.color, lineWidth: 1.5
                    )
                }
                .accessibilityHidden(true)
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
        .accessibilityLabel(Text(localized("Stop the reply", table: "Chat")))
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
