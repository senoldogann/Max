import AVFoundation
import MaxKit
import SwiftUI
import UIKit
import VisionKit

/// The unpaired iPhone's screen: scan the QR code on the Mac, or paste the
/// pairing link (the Simulator has no camera). The host is shown and
/// confirmed before any request; then the code is exchanged and the screen
/// waits for the Mac owner's approval.
struct PairingScreen: View {

    /// Called with the connected client and its token once the owner approves.
    let onPaired: (MaxClient, String) -> Void

    @State private var pastedLink = ""
    @State private var pendingLink: PairingLink?
    @State private var isScannerPresented = false
    /// The camera is off for Max, so the scan button gives way to the
    /// way to Settings. Checked again whenever the app comes back.
    @State private var isCameraDenied = false
    @State private var isWaitingForApproval = false
    @State private var failure: String?
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        VStack(spacing: 16) {
            Spacer(minLength: 0)
            MaxIcon.smartphone.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.text(
                "Pair this iPhone with Max on your Mac.",
                style: .body,
                color: .textSecondary
            )
            .multilineTextAlignment(.center)
            if isWaitingForApproval {
                waitingView
            } else {
                pairingControls
            }
            if let failure {
                MaxTheme.verbatim(failure, style: .body, color: .destructive)
                    .multilineTextAlignment(.center)
            }
            Spacer(minLength: 0)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
        .sheet(isPresented: $isScannerPresented) {
            PairingScannerView(
                onPayload: { payload in
                    isScannerPresented = false
                    confirm(payload)
                },
                onUnavailable: {
                    isScannerPresented = false
                    isCameraDenied = true
                }
            )
            .ignoresSafeArea()
        }
        .task { refreshCameraDenied() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { refreshCameraDenied() }
        }
        .alert(
            Text(verbatim: pendingLink.map { String(localized: "Connect to \($0.host)?") } ?? ""),
            isPresented: pendingLinkPresented
        ) {
            Button(String(localized: "Connect")) {
                if let link = pendingLink {
                    pendingLink = nil
                    Task { await pair(link) }
                }
            }
            Button(String(localized: "Cancel"), role: .cancel) {
                pendingLink = nil
            }
        }
    }

    private var pendingLinkPresented: Binding<Bool> {
        Binding(
            get: { pendingLink != nil },
            set: { if !$0 { pendingLink = nil } }
        )
    }

    private var waitingView: some View {
        VStack(spacing: 12) {
            ProgressView()
            MaxTheme.text(
                "Approve this iPhone on your Mac.",
                style: .body,
                color: .textSecondary
            )
            .multilineTextAlignment(.center)
        }
        .accessibilityElement(children: .combine)
    }

    private var pairingControls: some View {
        VStack(spacing: 12) {
            // Without a camera that can scan, as in the Simulator, the link
            // is pasted. A denied camera shows the way to Settings, never
            // a scanner that stays empty.
            if DataScannerViewController.isSupported && isCameraDenied {
                PairingCameraDeniedView()
            } else if DataScannerViewController.isSupported {
                Button {
                    Task { await openScanner() }
                } label: {
                    MaxTheme.text("Scan the code on your Mac", style: .body)
                        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                        .padding(.vertical, 10)
                        .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
            }
            TextField(String(localized: "Paste the pairing link"), text: $pastedLink)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .font(MaxTheme.TextStyle.body.font)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.vertical, 10)
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color,
                    in: RoundedRectangle(
                        cornerRadius: MaxTheme.Radius.card, style: .continuous
                    )
                )
                .onSubmit { confirm(pastedLink) }
            Button {
                confirm(pastedLink)
            } label: {
                MaxTheme.text("Connect", style: .body)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.vertical, 10)
                    .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .disabled(pastedLink.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
    }

    /// Opens the scanner once the camera is allowed, asking the first
    /// time; a refusal shows the way to Settings instead of an empty
    /// scanner.
    private func openScanner() async {
        switch await PairingCameraAccess.request() {
        case .granted:
            isCameraDenied = false
            isScannerPresented = true
        case .denied, .undetermined:
            isCameraDenied = true
        }
    }

    /// Reads the camera permission again, as after a trip to Settings.
    private func refreshCameraDenied() {
        isCameraDenied = PairingCameraAccess.from(AVCaptureDevice.authorizationStatus(for: .video)) == .denied
    }

    /// Validates the scanned or pasted link and asks before any request.
    private func confirm(_ text: String) {
        guard let link = parsePairingLink(text) else {
            failure = String(localized: "That pairing link is not valid.")
            return
        }
        failure = nil
        pendingLink = link
    }

    /// Exchanges the code, stores the token, then polls until the owner
    /// decides. A deny or the two-minute timeout revokes the token server
    /// side, so the Keychain is cleared and pairing starts over.
    private func pair(_ link: PairingLink) async {
        do {
            let result = try await exchangePairing(
                baseURL: link.baseURL,
                code: link.code,
                name: UIDevice.current.name,
                proofPublicKey: DeviceProofKeyStore().publicKeyForPairing(),
                session: .shared
            )
            try PairedDeviceStore.save(
                PairedCredentials(
                    baseURL: link.baseURL, deviceID: result.deviceID, token: result.token
                )
            )
            let client = MaxClient(
                baseURL: link.baseURL, deviceToken: result.token, session: .shared,
                diagnostics: .shared
            )
            isWaitingForApproval = true
            defer { isWaitingForApproval = false }
            if await waitForApproval(client: client) {
                onPaired(client, result.token)
            } else {
                do {
                    try PairedDeviceStore.clear()
                    failure = String(
                        localized: "Pairing was not approved. Try again from your Mac."
                    )
                } catch {
                    failure = error.localizedDescription
                }
            }
        } catch {
            if !Task.isCancelled {
                failure = error.localizedDescription
            }
        }
    }

    /// Retries every 3 seconds for up to 2 minutes while maxd answers
    /// "waiting for approval". Any other answer ends the wait.
    private func waitForApproval(client: MaxClient) async -> Bool {
        let deadline = Date().addingTimeInterval(120)
        while Date() < deadline {
            do {
                _ = try await client.serverInfo()
                return true
            } catch {
                if MaxKit.isWaitingForApproval(error) || MaxKit.isConnectionError(error) {
                    try? await Task.sleep(for: .seconds(3))
                    continue
                }
                return false
            }
        }
        return false
    }
}
