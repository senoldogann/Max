import SwiftUI

/// When the composer offers send instead of the microphone. Pure, so the tests cover it.
public enum ComposerSendRule {

    /// Text sends when it holds at least one character that is not whitespace.
    public static func canSend(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

/// What the microphone control shows for a dictation state. Pure, so the tests cover it
/// on state and identifiers.
///
/// Only the idle mic and the recording mic take a tap. While dictation starts, downloads its
/// model or finishes, the control waits: it draws progress or one still ring in `textTertiary`
/// and names the phase to VoiceOver, so a second tap that does nothing has a reason the owner
/// can see and hear (task 499).
public enum ComposerMicLook: Equatable, Sendable {
    /// The idle mic: a tap starts dictation.
    case record
    /// The recording mic in `destructive`: a tap stops dictation and finalizes the words.
    case stop
    /// A phase that takes no tap.
    case waiting(Wait)

    /// The three phases that take no tap.
    public enum Wait: String, CaseIterable, Equatable, Sendable {
        /// Asking for the microphone, checking the model and starting the capture.
        case starting
        /// Downloading the on-device model this locale needs.
        case downloading
        /// The microphone stopped; the recognizer is finalizing the last words.
        case finishing

        /// The accessibility identifier the waiting control carries: one per phase, so a UI
        /// test tells them apart without reading words.
        public var identifier: String { "chat-composer-\(rawValue)" }

        /// What VoiceOver says while the phase runs.
        public var label: LocalizedStringResource {
            switch self {
            case .starting: localized("Starting dictation…")
            case .downloading: localized("Downloading the dictation model…")
            case .finishing: localized("Finishing dictation…")
            }
        }
    }

    /// The look for a dictation state. Only a recording offers stop; a start, a download and
    /// a finish wait.
    public static func of(_ state: DictationState) -> ComposerMicLook {
        switch state {
        case .idle: .record
        case .recording: .stop
        case .starting: .waiting(.starting)
        case .downloading: .waiting(.downloading)
        case .finishing: .waiting(.finishing)
        }
    }

    /// True only for the two looks that take a tap now.
    public var acceptsTap: Bool {
        switch self {
        case .record, .stop: true
        case .waiting: false
        }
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
/// reply runs
/// and the field is empty, a filled stop circle follows the mic; typed text still sends,
/// and the engine queues it behind the reply.
///
/// The round controls draw at 36 pt inside a 44 pt touch target, so one line is 48 pt
/// tall with 2 pt around the targets. It carries the chrome circles' hairline and shadow,
/// so its edge shows on the light background too.
///
/// While the drawer covers the composer, the field leaves the accessibility tree
/// and gives up the keyboard, so VoiceOver stays in the drawer (task 301).
public struct Composer: View {

    /// The diameter of the round controls on the right.
    private static let controlSize: CGFloat = 36

    /// The composer's height while the draft is one line: a touch target with 2 pt above
    /// and below it.
    private static let oneLineHeight: CGFloat = MaxTheme.Spacing.minTouchTarget + 4

    /// The surface's corners: half the one-line height, so one line draws as a capsule.
    /// They stay this size as the draft grows. A capsule's corners grow with its height,
    /// and at four lines they cut the first and the last line off the surface.
    private static let cornerRadius: CGFloat = oneLineHeight / 2

    /// The room above and below the draft's text. With one line of body text the field
    /// is as tall as a touch target, so the first line keeps its place as lines are added
    /// and a long draft never touches the surface's top or bottom edge.
    private static let fieldVerticalPadding: CGFloat = 11

    /// The appearance store, when an app root injected one; previews and
    /// components without it draw the default look.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    @Binding private var text: String
    private let placeholder: LocalizedStringResource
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
        .padding(.trailing, 2)
        .padding(.vertical, 2)
        .frame(minHeight: Self.oneLineHeight)
        .maxRaisedSurface(
            RoundedRectangle(cornerRadius: Self.cornerRadius, style: .continuous),
            fill: .surface, border: .separator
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
        TextField(localized("Message"), text: $text,
            prompt: MaxTheme.text(placeholder, style: .body, color: .textTertiary),
            axis: .vertical
        )
            .textFieldStyle(.plain)
            // An empty field shows only its placeholder, on one line: the
            // capsule stays one line tall, and a long offline placeholder
            // measured at the zero width a window takes its minimum size
            // from cannot wrap into five lines and push the composer below
            // the window (task 570, PR #432). A draft still grows to five.
            .lineLimit(text.isEmpty ? 1...1 : 1...5)
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.TextStyle.body.colorToken.color)
            .onSubmit { send() }
            // A covered field is disabled as well as hidden: SwiftUI resigns
            // the keyboard of a disabled field, and a field that is only
            // hidden in the same update kept the keyboard up.
            .disabled(isRecording || coveredByDrawer)
            .accessibilityLabel(Text(localized("Message")))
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

    @ViewBuilder
    private var trailingControls: some View {
        if case let .waiting(wait) = micLook {
            waitingControl(wait)
        } else if micLook == .stop {
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.destructive.color))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Stop dictation")))
            .accessibilityIdentifier("chat-composer-stop")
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
            .accessibilityIdentifier("chat-composer-send")
        } else {
            HStack(spacing: 0) {
                Button(action: onMic) {
                    target(icon(.microphone, color: MaxTheme.ColorToken.textSecondary.color))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(localized("Record a voice message")))
                .accessibilityIdentifier("chat-composer-record")
                if let onStop {
                    stopButton(onStop)
                }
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
        .disabled(true)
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
