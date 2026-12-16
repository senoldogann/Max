import MaxKit
import SwiftUI

/// Settings → Browser: the owner's Chrome sign-ins in Max's profile.
///
/// Two owner-started actions, offered only when the engine lists the
/// `chrome_sign_in_import` feature: import the cookies of the owner's
/// Chrome (which must be quit first), ending with the count of cookies
/// Max can read back, and open an ordinary Chrome window on Max's
/// profile to sign in in, which the runs then use.
///
/// The import starts only after the owner confirms a dialog that says to
/// click Allow, never Always Allow, on the Keychain prompt and that Max's
/// browser will be signed in as the owner on those sites (docs/vault.md (c)).
struct MacBrowserSettingsPane: View {
    let client: MaxClient

    /// Whether the engine lists the feature; nil while the version loads.
    @State private var supported: Bool?
    /// The version answer the guarded profile calls check (task 526).
    @State private var engine: VersionOut?
    @State private var busy = false
    /// The import's consent dialog is up; nothing is sent until it is confirmed.
    @State private var confirmingImport = false
    @State private var resultText: String?
    @State private var errorText: String?

    var body: some View {
        Form {
            if let supported {
                if supported {
                    actions
                } else {
                    Section {
                        MaxTheme.text(
                            "Update Max to import your Chrome sign-ins.", style: .caption
                        )
                        if let errorText {
                            MaxTheme.verbatim(errorText, style: .caption, color: .destructiveText)
                                .accessibilityIdentifier("browser-profile-error")
                        }
                    }
                }
            } else {
                Section {
                    ProgressView()
                        .frame(maxWidth: .infinity)
                }
            }
        }
        .formStyle(.grouped)
        .task { await loadSupport() }
        .confirmationDialog(
            "Import your Chrome sign-ins?",
            isPresented: $confirmingImport,
            titleVisibility: .visible
        ) {
            Button {
                Task { await importSignIns() }
            } label: {
                Text("Import sign-ins")
            }
            .accessibilityIdentifier("browser-import-confirm")
            Button(role: .cancel) {} label: { Text("Cancel") }
                .accessibilityIdentifier("browser-import-cancel")
        } message: {
            Text(
                "Max copies your Chrome cookies into its own browser, so Max's browser will be signed in as you on those sites and can act there for you. macOS may ask for the Chrome Safe Storage key: click Allow, never Always Allow. Quit Chrome first."
            )
        }
    }

    @ViewBuilder
    private var actions: some View {
        Section {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Import sign-ins from Chrome")
                    MaxTheme.text(
                        "Copies only the cookies of your Chrome profile into Max's, so Max's browser is signed in as you on those sites. Quit Chrome first. If macOS asks for the Chrome Safe Storage key, click Allow, never Always Allow.",
                        style: .caption
                    )
                }
                Spacer()
                Button("Import") {
                    confirmingImport = true
                }
                .maxPointerCursor()
                .disabled(busy)
                .accessibilityIdentifier("browser-import-chrome")
            }
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Sign in in a Chrome window")
                    MaxTheme.text(
                        "Opens Max's profile in an ordinary Chrome window. Sign in there, quit the window, and Max uses that sign-in.",
                        style: .caption
                    )
                }
                Spacer()
                Button("Open sign-in window") {
                    Task { await openSignInWindow() }
                }
                .maxPointerCursor()
                .disabled(busy)
                .accessibilityIdentifier("browser-open-sign-in-window")
            }
            if busy {
                ProgressView()
                    .frame(maxWidth: .infinity)
            }
            if let resultText {
                MaxTheme.verbatim(resultText, style: .caption)
                    .accessibilityIdentifier("browser-profile-result")
            }
            if let errorText {
                MaxTheme.verbatim(errorText, style: .caption, color: .destructiveText)
                    .accessibilityIdentifier("browser-profile-error")
            }
        } footer: {
            MaxTheme.text(
                "Max browses in its own Chrome profile. Your passwords and history stay in your Chrome.",
                style: .caption
            )
        }
    }

    private func loadSupport() async {
        do {
            let info = try await client.serverInfo()
            engine = info
            supported = info.supports(.chromeSignInImport)
        } catch {
            supported = false
            errorText = browserProfileErrorText(for: error)
        }
    }

    private func importSignIns() async {
        busy = true
        resultText = nil
        errorText = nil
        defer { busy = false }
        guard let engine else { return }
        do {
            let result = try await client.importChromeSignIns(engine: engine)
            resultText = String(
                localized:
                    "Imported your Chrome sign-ins. Max can read \(result.readableCookies) cookies."
            )
            if let stagingLeft = result.stagingLeft {
                resultText = (resultText ?? "") + " " + String(
                    localized: "Delete this leftover folder: \(stagingLeft)"
                )
            }
        } catch {
            errorText = browserProfileErrorText(for: error)
        }
    }

    private func openSignInWindow() async {
        busy = true
        resultText = nil
        errorText = nil
        defer { busy = false }
        guard let engine else { return }
        do {
            _ = try await client.openSignInWindow(engine: engine)
            resultText = String(
                localized: "Sign in in the Chrome window, then quit it. Max will use that sign-in."
            )
        } catch {
            errorText = browserProfileErrorText(for: error)
        }
    }
}
