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
    /// True while the field is cleared by the app, so the clear itself
    /// sends no backspaces into the page.
    @State private var clearingField = false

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
                    MaxTheme.text(localized("You have control"), style: .caption)
                        .accessibilityIdentifier("live-you-have-control")
                    Spacer()
                    controlButton(
                        model.helpPending ? "Continue" : "Hand back",
                        identifier: "live-hand-back"
                    ) {
                        clearField()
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
                clearField()
            }
        }
    }

    private func controlButton(
        _ title: String.LocalizationValue,
        identifier: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            MaxTheme.text(localized(title), style: .body)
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
            TextField(localized("Type into the page"), text: $typedText)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled(true)
                .textInputAutocapitalization(.never)
                .submitLabel(.return)
                .onSubmit { submitField() }
                .onChange(of: typedText) { old, new in
                    if clearingField {
                        clearingField = false
                        return
                    }
                    model.sendInput(liveTextDeltaEvents(from: old, to: new))
                }
                .accessibilityIdentifier("live-keyboard-field")
            controlButton("Enter", identifier: "live-key-enter") {
                submitField()
            }
            .frame(width: 88)
        }
    }

    private func submitField() {
        model.sendInput([.key("Enter")])
        clearField()
    }
    #endif

    private func clearField() {
        guard !typedText.isEmpty else { return }
        clearingField = true
        typedText = ""
    }
}
