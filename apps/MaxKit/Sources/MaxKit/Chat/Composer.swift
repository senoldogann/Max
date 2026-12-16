import SwiftUI

/// The message composer: one glass capsule with the field, `mic` or send, and stop
/// while Max replies. Where attachments are possible a plus menu stands at the
/// field's left and pending attachments draw as chips above the field, inside
/// the surface. It is a capsule while the draft is one line, and grows into a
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
/// tall with 2 pt around the targets. The capsule is Liquid Glass from the shared
/// dress; send and stop are the one primary action, prominent glass tinted with
/// the chat accent. On the Mac it is the floating 64 pt pill of `docs/mac-design.md`
/// instead, with the chat text at `macChatBody`.
///
/// While the drawer covers the composer, the field and each trailing button
/// leave the accessibility tree one by one and the field gives up the
/// keyboard, so VoiceOver stays in the drawer (tasks 301 and 656).
public struct Composer: View {
    /// The Mac field's text size, scaling with Dynamic Type from
    /// `macChatBody`'s 16 pt base; on iOS the field keeps the `body`
    /// style, which scales on its own and ignores this metric.
    @ScaledMetric(relativeTo: .body) private var macChatSize: CGFloat = 16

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
    ///   - attachments: The pending attachments, as chips above the field.
    ///   - canAttach: Whether the plus menu shows; `onAttach` presents its picker.
    ///   - onRemoveAttachment: Runs for a chip's remove button.
    ///   - onRetryAttachment: Runs for a failed chip's "Try again".
    ///   - canSend: Whether send is offered; nil applies the text-only rule.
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
        self.placeholderColor = placeholderColor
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
        // The plus takes the left room the margin had, as the
        // controls take the right.
        .padding(.leading, showsAttach ? ComposerMetrics.trailingPadding : MaxTheme.Spacing.screenMargin)
        .padding(.trailing, ComposerMetrics.trailingPadding)
        .padding(.vertical, ComposerMetrics.verticalPadding)
        .frame(minHeight: ComposerMetrics.oneLineHeight)
        .maxGlassSurface(
            RoundedRectangle(cornerRadius: ComposerMetrics.cornerRadius, style: .continuous)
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
            prompt: MaxTheme.text(
                placeholder, style: ComposerMetrics.fieldTextStyle, color: placeholderColor,
                scaledSize: macChatSize
            ),
            axis: .vertical
        )
            .textFieldStyle(.plain)
            // An empty field shows only its placeholder, on one line: the
            // capsule stays one line tall, and a long offline placeholder
            // measured at the zero width a window takes its minimum size
            // from cannot wrap into five lines and push the composer below
            // the window (task 570, PR #432). A draft still grows to five.
            .lineLimit(text.isEmpty ? 1...1 : 1...5)
            .font(ComposerMetrics.fieldTextStyle.font(atScaledSize: macChatSize))
            .foregroundStyle(ComposerMetrics.fieldTextStyle.colorToken.color)
            .onSubmit { send() }
            // A covered field is disabled as well as hidden: SwiftUI resigns
            // the keyboard of a disabled field, and a field that is only
            // hidden in the same update kept the keyboard up.
            .disabled(isRecording || coveredByDrawer)
            .accessibilityLabel(Text(localized("Message", table: "Shared")))
            .accessibilitySortPriority(1)
            // The field is hidden on its own, not only with the capsule around it:
            // a first-responder field kept its element under a hidden container.
            .accessibilityHidden(isCovered)
            .accessibilityIdentifier("chat-composer-field")
            .padding(.vertical, ComposerMetrics.fieldVerticalPadding)
    }

    /// Whether the open drawer covers this composer (its covered case).
    private var isCovered: Bool {
        DrawerCoveredControl.composer.isCovered(drawerOpen: coveredByDrawer)
    }

    /// Dictation holds the field: recording, or finalizing the last words.
    private var isRecording: Bool {
        dictation == .recording || dictation == .finishing
    }

    /// The mic control's look for the dictation state the screen passed.
    private var micLook: ComposerMicLook { .of(dictation) }

    /// The plus menu shows only where attaching is possible and the
    /// screen can present a picker for it.
    private var showsAttach: Bool {
        canAttach && onAttach != nil
    }

    /// The plus at the field's left: a menu, never a bare tap, so the
    /// owner picks the source. The Mac offers only the file.
    private func attachMenu(_ onAttach: @escaping (AttachAction) -> Void) -> some View {
        Menu {
            #if os(iOS)
                attachItem(.takePhoto, icon: .camera, title: localized("Take a photo", table: "Chat"), onAttach)
                attachItem(
                    .choosePhotoOrVideo, icon: .image,
                    title: localized("Choose a photo or video", table: "Chat"), onAttach
                )
            #endif
            attachItem(.chooseFile, icon: .paperclip, title: localized("Choose a file", table: "Chat"), onAttach)
        } label: {
            target(icon(.plus, color: MaxTheme.ColorToken.textSecondary.color))
        }
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .disabled(isRecording || coveredByDrawer)
        .accessibilityLabel(Text(localized("Add an attachment", table: "Chat"))).accessibilitySortPriority(3)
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

    /// The controls on the right, in the order the pure rule gives them.
    private var trailingControls: some View {
        HStack(spacing: 0) {
            ForEach(
                ComposerTrailing.controls(
                    dictation: dictation,
                    canSend: showsSend,
                    canStopReply: onStop != nil
                ),
                id: \.self
            ) { control in
                // Hidden at the button's own leaf under the composer's
                // case, not only with the capsule (task 656).
                trailingControl(control)
                    .accessibilityHidden(isCovered)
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
            // While a reply runs the stop control would show beside an
            // empty draft, so its presence is the replying signal: the
            // circle queues instead of sending (task 803).
            let look = ComposerSendLook.of(replying: onStop != nil)
            Button { send() } label: {
                target(
                    icon(look.icon, color: Color(pair: appearance.tokens.onAccent))
                        .frame(width: ComposerMetrics.controlSize, height: ComposerMetrics.controlSize)
                        .maxProminentGlassSurface(
                            Circle(), tint: Color(pair: appearance.tokens.accent)
                        )
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(look.label))
            .accessibilityValue(Text(verbatim: look.value))
            .accessibilityIdentifier("composer-send")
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
            target(ComposerWaitingGlyph(wait: wait))
        }
        .buttonStyle(.plain)
        .disabled(!micLook.acceptsTap)
        .accessibilityLabel(Text(wait.label))
        .accessibilityIdentifier(wait.identifier)
    }

    /// A filled circle in the chat accent with a small rounded square: stop.
    private func stopButton(_ onStop: @escaping () -> Void) -> some View {
        Button(action: onStop) {
            target(
                RoundedRectangle(cornerRadius: 2, style: .continuous)
                    .fill(Color(pair: appearance.tokens.onAccent))
                    .frame(width: 12, height: 12)
                    .frame(width: ComposerMetrics.controlSize, height: ComposerMetrics.controlSize)
                    .maxProminentGlassSurface(
                            Circle(), tint: Color(pair: appearance.tokens.accent)
                        )
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(localized("Stop the reply", table: "Chat")))
        .accessibilityIdentifier("chat-stop-reply")
    }

    /// A control's 44 pt touch target around its smaller drawing.
    private func target(_ content: some View) -> some View {
        content
            .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
            .contentShape(Circle()).maxPointerCursor()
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
