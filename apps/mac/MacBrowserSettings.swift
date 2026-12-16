import MaxKit
import SwiftUI

/// Settings → Browser: sign in directly in Max's dedicated browser.
struct MacBrowserSettingsPane: View {
    let client: MaxClient

    /// Whether the engine lists the feature; nil while the version loads.
    @State private var supported: Bool?
    /// The version answer the guarded profile calls check (task 526).
    @State private var engine: VersionOut?
    @State private var busy = false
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
                            "Update Max to open a sign-in window.", style: .caption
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
    }

    @ViewBuilder
    private var actions: some View {
        Section {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Import sign-ins from Chrome")
                    MaxTheme.text(
                        "Your Max browser profile stays unchanged.",
                        style: .caption
                    )
                }
                Spacer()
                Button("Import") {
                    // Older engines advertise the same capability. Never send an import request.
                    errorText = nil
                    resultText = String(
                        localized:
                        "Chrome sign-ins can't be imported. Choose Open sign-in window to sign in directly in Max's browser."
                    )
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
