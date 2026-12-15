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
    @State private var phase: PairingPhase
    @State private var isScannerPresented = false
    /// The camera is off for Max, so the scan button gives way to the
    /// way to Settings. Checked again whenever the app comes back.
    @State private var isCameraDenied = false
    @State private var failure: String?
    @Environment(\.scenePhase) private var scenePhase

    init(waitingFor credentials: PairedCredentials?, onPaired: @escaping (MaxClient, String) -> Void) {
        self.onPaired = onPaired
        _phase = State(initialValue: credentials.map(PairingPhase.waiting) ?? .idle)
    }

    private var waitingCredentials: PairedCredentials? {
        guard case .waiting(let credentials) = phase else { return nil }
        return credentials
    }

    private var shouldPoll: Bool { waitingCredentials != nil && scenePhase == .active }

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
            switch phase {
            case .idle, .confirming:
                pairingControls
            case .exchanging:
                ProgressView()
            case .waiting:
                waitingView
            case .paused(let credentials):
                pausedView(credentials)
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
        .accessibilityIdentifier("pairing-screen")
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
        .task(id: shouldPoll) {
            guard shouldPoll, let credentials = waitingCredentials else { return }
            await waitForApproval(credentials)
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { refreshCameraDenied() }
        }
        .alert(
            Text(verbatim: confirmingLink.map { String(localized: "Connect to \($0.host)?") } ?? ""),
            isPresented: pendingLinkPresented
        ) {
            Button(String(localized: "Connect")) {
                guard let link = confirmingLink else { return }
                phase = .idle
                Task { await pair(link) }
            }
            Button(String(localized: "Cancel"), role: .cancel) {
                if confirmingLink != nil { phase = .idle }
            }
        }
    }

    private var confirmingLink: PairingLink? {
        guard case .confirming(let link) = phase else { return nil }
        return link
    }

    private var pendingLinkPresented: Binding<Bool> {
        Binding(
            get: { confirmingLink != nil },
            set: { if !$0, confirmingLink != nil { phase = .idle } }
        )
    }

    private func pausedView(_ credentials: PairedCredentials) -> some View {
        VStack(spacing: 12) {
            MaxTheme.text("Pairing is still unconfirmed.", style: .body, color: .textSecondary)
            Button(String(localized: "Check again")) {
                guard phase == .paused(credentials) else { return }
                failure = nil
                phase = .waiting(credentials)
            }
            Button(String(localized: "Start over"), role: .destructive) {
                guard phase == .paused(credentials) else { return }
                clearAttempt(credentials, refused: false)
            }
        }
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
        guard phase == .idle else { return }
        guard let link = parsePairingLink(text) else {
            failure = String(localized: "That pairing link is not valid.")
            return
        }
        failure = nil
        phase = .confirming(link)
    }

    /// Only one code exchange can be in flight. The result is not an
    /// active credential until Max on the Mac confirms the pairing.
    private func pair(_ link: PairingLink) async {
        guard phase == .idle else { return }
        phase = .exchanging
        do {
            let result = try await exchangePairing(
                baseURL: link.baseURL,
                code: link.code,
                name: UIDevice.current.name,
                proofPublicKey: DeviceProofKeyStore().publicKeyForPairing(),
                session: .shared
            )
            guard phase == .exchanging else { return }
            if Task.isCancelled {
                phase = .idle
                return
            }
            let credentials = PairedCredentials(
                baseURL: link.baseURL, deviceID: result.deviceID, token: result.token
            )
            guard try PairedDeviceStore.saveIfUnpaired(credentials) else {
                phase = .idle
                failure = String(localized: "The pairing changed. Open Max again.")
                return
            }
            phase = .waiting(credentials)
        } catch {
            phase = .idle
            if !Task.isCancelled { failure = ownerFacingErrorText(for: error) }
        }
    }

    /// The local budget pauses polling, never clears a pending pairing.
    /// On a foreground return a new pass asks the Mac before deciding.
    private func waitForApproval(_ credentials: PairedCredentials) async {
        let client = MaxClient(
            baseURL: credentials.baseURL, deviceToken: credentials.token,
            session: .shared, diagnostics: .shared
        )
        let clock = ContinuousClock()
        let deadline = clock.now.advanced(by: .seconds(120))
        repeat {
            let answer: Result<VersionOut, any Error>
            do { answer = .success(try await client.serverInfo()) }
            catch { answer = .failure(error) }
            guard !Task.isCancelled, phase == .waiting(credentials) else { return }
            do {
                guard try PairedDeviceStore.load() == credentials else {
                    phase = .idle
                    failure = String(localized: "The pairing changed. Open Max again.")
                    return
                }
            } catch {
                failure = ownerFacingErrorText(for: error)
                phase = .paused(credentials)
                return
            }
            switch pairingWaitDecision(answer: answer) {
            case .approved:
                onPaired(client, credentials.token)
                return
            case .refused:
                clearAttempt(credentials, refused: true)
                return
            case .paused:
                phase = .paused(credentials)
                return
            case .keepWaiting:
                if clock.now >= deadline { break }
                do { try await clock.sleep(for: .seconds(3)) }
                catch { return }
                continue
            }
            break
        } while !Task.isCancelled
        if !Task.isCancelled, phase == .waiting(credentials) {
            phase = .paused(credentials)
        }
    }

    private func clearAttempt(_ credentials: PairedCredentials, refused: Bool) {
        do {
            let removed = try PairedDeviceStore.clear(matching: credentials)
            phase = .idle
            if !removed, try PairedDeviceStore.load() != nil {
                failure = String(localized: "The pairing changed. Open Max again.")
            } else {
                failure = refused ? String(localized: "Pairing was not approved. Try again from your Mac.") : nil
            }
        } catch {
            failure = ownerFacingErrorText(for: error)
            phase = .paused(credentials)
        }
    }
}

private enum PairingPhase: Equatable {
    case idle
    case confirming(PairingLink)
    case exchanging
    case waiting(PairedCredentials)
    case paused(PairedCredentials)
}
