import SwiftUI

/// The controls under the live picture: take control of the run (or
/// finish this step yourself), and while the owner holds it, hand it
/// back and, on the iPhone, type into the page from a keyboard field.
/// Nothing shows when the engine does not list `live_remote_input` or
/// no run is named, so an older engine simply has no buttons to refuse.
struct LiveControlControls: View {
    @Bindable var model: LiveViewModel

    init(model: LiveViewModel) {
        self.model = model
    }

    /// What the iPhone keyboard field holds. It is the owner's typing on
    /// its way to the page, kept only here and cleared on hand-back.
    @State private var typedText = ""
    #if os(iOS)
    @FocusState private var keyboardFocused: Bool
    #endif

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if model.canTakeControl {
                HStack(spacing: 8) {
                    controlButton("Take control", identifier: "live-take-control") {
                        Task { await model.takeControl(finishStep: model.helpPending) }
                    }
                    // While help waits, taking control already is
                    // finishing the step: one button, not two.
                    if !model.helpPending {
                        controlButton(
                            "Finish this step yourself", identifier: "live-finish-step"
                        ) {
                            Task { await model.takeControl(finishStep: true) }
                        }
                    }
                }
            } else if model.canSendInput {
                HStack(spacing: 8) {
                    MaxTheme.text(localized("You have control", table: "Live"), style: .caption)
                        .accessibilityIdentifier("live-you-have-control")
                    Spacer()
                    controlButton(
                        model.helpPending ? "Continue" : "Hand back",
                        identifier: "live-hand-back"
                    ) {
                        closeKeyboard()
                        Task { await model.handBack() }
                    }
                }
                #if os(iOS)
                keyboardField
                #endif
            }
            if let error = model.controlErrorMessage {
                MaxTheme.verbatim(error, style: .caption)
                    .accessibilityIdentifier("live-control-error")
            }
        }
        .onChange(of: model.canSendInput) { _, holding in
            if !holding {
                closeKeyboard()
            }
        }
        .onChange(of: model.controlRunID) { _, _ in closeKeyboard() }
        .onDisappear { closeKeyboard() }
    }

    private func controlButton(
        _ title: String.LocalizationValue,
        identifier: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            MaxTheme.text(localized(title, table: "Live"), style: .body)
                .frame(maxWidth: .infinity, minHeight: 44)
                .padding(.horizontal, 12)
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color, in: Capsule()
                )
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }

    #if os(iOS)
    /// Typing goes to the page as it is typed: each change sends the
    /// difference, and Return sends Enter and starts the field again.
    private var keyboardField: some View {
        HStack(spacing: 8) {
            TextField(localized("Type into the page", table: "Live"), text: keyboardText)
                .focused($keyboardFocused)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled(true)
                .textInputAutocapitalization(.never)
                .submitLabel(.return)
                .onSubmit { submitField() }
                .accessibilityIdentifier("live-keyboard-field")
            controlButton("Enter", identifier: "live-key-enter") {
                submitField()
            }
            .frame(width: 88)
        }
    }

    // Only edits through the text field travel. Clearing local state for
    // Enter, hand-back or reconnect is not a remote deletion.
    private var keyboardText: Binding<String> {
        Binding(
            get: { typedText },
            set: { new in
                guard model.canSendInput else { return }
                let events = liveTextDeltaEvents(from: typedText, to: new)
                typedText = new
                model.sendInput(events)
            }
        )
    }

    private func submitField() {
        model.sendInput([.key("Enter")])
        typedText = ""
    }
    #endif

    private func closeKeyboard() {
        #if os(iOS)
        keyboardFocused = false
        #endif
        typedText = ""
    }
}
