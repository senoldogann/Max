import MaxKit
import SwiftUI

/// The welcome window's "What should I call you?" section: a name and, for a
/// Turkish app, the sen/siz choice. It shows only while the session has
/// something to ask; Save writes the notes into MEMORY.md and Skip closes the
/// question for good on this Mac.
struct OwnerNotesSection: View {
    @Bindable var session: OwnerNotesSession
    @State private var name = ""
    @State private var addressForm = OwnerAddressForm.informal
    private let asksAddressForm = appLanguageIsTurkish(
        languageCode: Bundle.main.preferredLocalizations.first ?? ""
    )

    var body: some View {
        if session.stage == .asking || session.stage == .saving {
            Section {
                OwnerNotesFields(
                    name: $name, addressForm: $addressForm,
                    asksAddressForm: asksAddressForm, onSubmit: save
                )
                if let issue = session.issue {
                    MaxTheme.verbatim(issue, style: .caption, color: .destructiveText)
                }
                HStack {
                    Spacer()
                    Button("Skip") { session.skip() }
                        .buttonStyle(MacSecondaryButtonStyle())
                    Button("Save", action: save)
                        .buttonStyle(MacPrimaryButtonStyle())
                        .disabled(ownerNotesName(fromInput: name) == nil)
                }
                .disabled(session.stage == .saving)
            } header: {
                Text("What should I call you?")
            } footer: {
                MaxTheme.text(
                    "Max keeps this in Memory. You can change it there any time.", style: .caption
                )
            }
        }
    }

    private func save() {
        let form: OwnerAddressForm? = asksAddressForm ? addressForm : nil
        Task { await session.submit(name: name, addressForm: form) }
    }
}
