import SwiftUI

/// The question's fields, shared by the Mac welcome window and the iPhone
/// sheet: a name field and, for a Turkish app, the sen/siz choice. Each
/// platform adds its own Save and Skip buttons around it.
public struct OwnerNotesFields: View {
    @Binding private var name: String
    @Binding private var addressForm: OwnerAddressForm
    private let asksAddressForm: Bool
    private let onSubmit: () -> Void

    public init(
        name: Binding<String>, addressForm: Binding<OwnerAddressForm>,
        asksAddressForm: Bool, onSubmit: @escaping () -> Void
    ) {
        _name = name
        _addressForm = addressForm
        self.asksAddressForm = asksAddressForm
        self.onSubmit = onSubmit
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField(
                text: $name,
                prompt: Text(localized("Your name", table: "Memory"))
            ) {
                Text(localized("Your name", table: "Memory"))
            }
            .textFieldStyle(.roundedBorder)
            .submitLabel(.done)
            .onSubmit(onSubmit)
            if asksAddressForm {
                VStack(alignment: .leading, spacing: 6) {
                    MaxTheme.text(localized("How should I address you?", table: "Memory"), style: .caption)
                    Picker(selection: $addressForm) {
                        // Turkish words, never looked up: "Sen" stays "Sen" in every UI locale.
                        Text(verbatim: "Sen").tag(OwnerAddressForm.informal)
                        Text(verbatim: "Siz").tag(OwnerAddressForm.formal)
                    } label: {
                        Text(localized("How should I address you?", table: "Memory"))
                    }
                    .pickerStyle(.segmented)
                    .maxPointerCursor()
                    .labelsHidden()
                }
            }
        }
    }
}
