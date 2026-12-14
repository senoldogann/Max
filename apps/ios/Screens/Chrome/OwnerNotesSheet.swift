import MaxKit
import SwiftUI

/// The onboarding question on the iPhone, as a small sheet over the app the
/// first time it connects: "What should I call you?", a name and, for a
/// Turkish app, the sen/siz choice. Save writes the notes into MEMORY.md;
/// Skip closes the question for good on this iPhone.
struct OwnerNotesSheet: View {
    @Bindable var session: OwnerNotesSession
    @State private var name = ""
    @State private var addressForm = OwnerAddressForm.informal
    private let asksAddressForm = appLanguageIsTurkish(
        languageCode: Bundle.main.preferredLocalizations.first ?? ""
    )

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            MaxTheme.text("What should I call you?", style: .screenTitle)
            MaxTheme.text(
                "Max keeps this in Memory. You can change it there any time.",
                style: .rowSubtitle
            )
            OwnerNotesFields(
                name: $name, addressForm: $addressForm,
                asksAddressForm: asksAddressForm, onSubmit: save
            )
            if let issue = session.issue {
                MaxTheme.verbatim(issue, style: .caption, color: .destructive)
            }
            Spacer(minLength: 0)
            HStack(spacing: 12) {
                Button { session.skip() } label: {
                    MaxTheme.text("Skip", style: .namePill).frame(maxWidth: .infinity)
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                Button(action: save) {
                    MaxTheme.text("Save", style: .namePill).frame(maxWidth: .infinity)
                }
                .buttonStyle(MaxPrimaryCapsuleStyle())
                .disabled(ownerNotesName(fromInput: name) == nil)
            }
            .disabled(session.stage == .saving)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .padding(.top, 8)
        .background(MaxTheme.ColorToken.background.color)
        .presentationDetents([.medium])
        .presentationDragIndicator(.visible)
        .interactiveDismissDisabled(session.stage == .saving)
    }

    private func save() {
        let form: OwnerAddressForm? = asksAddressForm ? addressForm : nil
        Task { await session.submit(name: name, addressForm: form) }
    }
}
