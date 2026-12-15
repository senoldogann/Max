import SwiftUI

/// When the composer offers send instead of the microphone. Pure, so the tests cover it.
public enum ComposerSendRule {

    /// Text sends when it holds at least one character that is not whitespace.
    public static func canSend(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// With attachments, send is offered when the text is not blank or at
    /// least one attachment is ready, and never while a chip is still
    /// preparing, uploading or failed: a message never goes without its
    /// file, and a failed chip is retried or removed first.
    public static func canSend(
        text: String, readyAttachments: Int, blockingAttachments: Int
    ) -> Bool {
        blockingAttachments == 0 && (canSend(text) || readyAttachments > 0)
    }
}

/// What the composer's plus menu asks the screen to present. The Mac
/// menu offers only the file; the camera and the photo library are
/// iPhone entries (docs/composer-attachments.md, decided 1).
public enum AttachAction: Sendable {
    case takePhoto
    case choosePhoto
    case chooseFile
}

/// The message composer: one raised surface with the field, `mic` or send, and stop
/// while Max replies. Where attachments are possible a plus menu stands at the
/// field's left and pending attachments draw as chips above the field, inside
/// the surface. It is a capsule while the draft is one line, and grows into a
/// rounded rectangle with the same corners up to five lines.
///
/// It holds no networking and no send logic beyond the rule above: the screen owns the text
/// through the binding, and the closures say what the controls do. While recording, the
/// field shows the partial transcript and stays uneditable, and the mic control stays put
/// instead of switching to send, so tapping it again stops dictation. While dictation starts,
/// downloads or finishes, the mic control takes no tap. While a reply runs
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
    /// The pending attachments, drawn as chips above the field.
    private let attachments: [PendingAttachment]
    /// Whether the plus menu shows: the engine lists attachments and
    /// this chat may take them now. Hidden, never disabled, otherwise.
    private let canAttach: Bool
    private let onAttach: ((AttachAction) -> Void)?
    private let onRemoveAttachment: ((UUID) -> Void)?
    private let onRetryAttachment: ((UUID) -> Void)?
    /// Whether send is offered, when the screen knows more than the
    /// text rule (ready attachments, blocking chips); nil keeps the
    /// text-only rule.
    private let canSend: Bool?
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
    ///   - attachments: The pending attachments, as chips above the field.
    ///   - canAttach: Whether the plus menu shows; `onAttach` presents its picker.
    ///   - onRemoveAttachment: Runs for a chip's remove button.
    ///   - onRetryAttachment: Runs for a failed chip's "Try again".
    ///   - canSend: Whether send is offered; nil applies the text-only rule.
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
        isFocused: FocusState<Bool>.Binding? = nil,
        attachments: [PendingAttachment] = [],
        canAttach: Bool = false,
        onAttach: ((AttachAction) -> Void)? = nil,
        onRemoveAttachment: ((UUID) -> Void)? = nil,
        onRetryAttachment: ((UUID) -> Void)? = nil,
        canSend: Bool? = nil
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
        self.attachments = attachments
        self.canAttach = canAttach
        self.onAttach = onAttach
        self.onRemoveAttachment = onRemoveAttachment
        self.onRetryAttachment = onRetryAttachment
        self.canSend = canSend
    }

    public var body: some View {
        VStack(spacing: 6) {
            if !attachments.isEmpty {
                AttachmentChips(
                    attachments: attachments,
                    onRemove: { onRemoveAttachment?($0) },
                    onRetry: { onRetryAttachment?($0) }
                )
                // VoiceOver: plus, chips, field. The chips line up
                // with the field's inset; the plus took the left room.
                .accessibilitySortPriority(2)
                .padding(.leading, showsAttach ? MaxTheme.Spacing.screenMargin - 2 : 0)
                .padding(.trailing, MaxTheme.Spacing.screenMargin - 2)
                .padding(.top, 6)
            }
            HStack(spacing: 6) {
                if showsAttach, let onAttach {
                    attachMenu(onAttach)
                }
                focusedField
                trailingControls
            }
        }
        .padding(.leading, showsAttach ? 2 : MaxTheme.Spacing.screenMargin)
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
            .accessibilitySortPriority(1)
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

    /// The mic control takes a tap only when it starts or stops dictation now.
    private var acceptsMicTap: Bool {
        dictation == .idle || dictation == .recording
    }

    /// The plus menu shows only where attaching is possible and the
    /// screen can present a picker for it.
    private var showsAttach: Bool {
        canAttach && onAttach != nil
    }

    /// The plus at the field's left: a menu, never a bare tap, so the
    /// owner picks the source. The Mac offers only the file, which
    /// also covers Continuity Camera through the open panel.
    private func attachMenu(_ onAttach: @escaping (AttachAction) -> Void) -> some View {
        Menu {
            #if os(iOS)
                attachItem(.takePhoto, icon: .camera, title: localized("Take a photo"), onAttach)
                attachItem(.choosePhoto, icon: .image, title: localized("Choose a photo"), onAttach)
            #endif
            attachItem(.chooseFile, icon: .paperclip, title: localized("Choose a file"), onAttach)
        } label: {
            target(icon(.plus, color: MaxTheme.ColorToken.textSecondary.color))
        }
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .disabled(isRecording || coveredByDrawer)
        .accessibilityLabel(Text(localized("Add an attachment"))).accessibilitySortPriority(3)
        .accessibilityIdentifier("chat-composer-attach")
    }

    private func attachItem(
        _ action: AttachAction, icon: MaxIcon, title: LocalizedStringResource,
        _ onAttach: @escaping (AttachAction) -> Void
    ) -> some View {
        Button {
            onAttach(action)
        } label: {
            Label {
                Text(title)
            } icon: {
                icon.view(size: 20)
            }
        }
    }

    /// Whether send replaces the microphone: the screen's word when it
    /// gave one (attachments ready), else the text rule.
    private var showsSend: Bool {
        canSend ?? ComposerSendRule.canSend(text)
    }

    /// Sends only when the draft has content: text, or a ready
    /// attachment the screen counted.
    private func send() {
        guard showsSend else { return }
        onSend()
    }

    @ViewBuilder
    private var trailingControls: some View {
        if isRecording {
            Button(action: onMic) {
                target(icon(.microphone, color: MaxTheme.ColorToken.destructive.color))
            }
            .buttonStyle(.plain)
            .disabled(!acceptsMicTap)
            .accessibilityLabel(Text(localized("Stop dictation")))
        } else if showsSend {
            // Send takes the microphone's place, attachment-only drafts
            // included; a running reply keeps its stop beside send, so
            // queueing a message never hides the way to stop Max.
            HStack(spacing: 0) {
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
                if let onStop {
                    stopButton(onStop)
                }
            }
        } else {
            HStack(spacing: 0) {
                Button(action: onMic) {
                    target(icon(.microphone, color: MaxTheme.ColorToken.textSecondary.color))
                }
                .buttonStyle(.plain)
                .disabled(!acceptsMicTap)
                .accessibilityLabel(Text(localized("Record a voice message")))
                .accessibilityIdentifier("chat-composer-record")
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
