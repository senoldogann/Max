import AppKit
import MaxKit
import SwiftUI

/// A floating, non-modal panel that asks the owner whether a device may
/// pair, or tells them a request lapsed.
///
/// It has no close button: a question is answered with Pair or Don't pair,
/// and notices with OK. It floats above other apps' windows on every Space,
/// full-screen ones included, so a request is seen even while Max is in the
/// background, and it never blocks the main run loop the way
/// `NSAlert.runModal` would. It never becomes key, not even when clicked:
/// keystrokes, Return, Escape, Tab and Space included, never reach its
/// buttons, so approving takes a deliberate click.
@MainActor
final class PairingPromptPanel {
    private let panel: NSPanel

    init(notifier: PairingNotifier) {
        let hosting = NSHostingController(rootView: PairingPromptView(notifier: notifier))
        hosting.sizingOptions = [.preferredContentSize]
        // Non-activating, set at creation as AppKit requires: only such a
        // panel shows over another app's full-screen Space, and clicking it
        // leaves the owner's current app active.
        panel = UnfocusablePanel(
            contentRect: .zero,
            styleMask: [.titled, .fullSizeContentView, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.contentViewController = hosting
        panel.titlebarAppearsTransparent = true
        panel.titleVisibility = .hidden
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isReleasedWhenClosed = false
        panel.center()
    }

    /// True while the panel is on screen; false after Max was hidden.
    var isVisible: Bool { panel.isVisible }

    /// Brings the panel to the front without taking keyboard focus, after
    /// unhiding Max when the owner hid it.
    func present() {
        if NSApp.isHidden {
            NSApp.unhideWithoutActivation()
        }
        panel.orderFrontRegardless()
    }

    func close() {
        panel.orderOut(nil)
    }
}

/// A panel that can never be the key window, so no keystroke reaches it.
private final class UnfocusablePanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// The panel's content: the question for the device on screen, with a live
/// countdown to maxd's deadline, and any notice under it.
private struct PairingPromptView: View {
    /// How long the buttons wait after a new device comes on screen, so a
    /// click or double-click meant for the previous one cannot answer it.
    private static let armDelay: Duration = .seconds(1)

    let notifier: PairingNotifier
    @Environment(\.locale) private var locale
    /// The device the buttons may answer; set `armDelay` after it appeared.
    @State private var armed: Arm?

    private struct Arm: Hashable {
        let device: PendingDevice
        let epoch: UUID
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let device = notifier.prompt.asking {
                question(for: device)
            }
            if !notifier.notices.isEmpty {
                noticeRows(notifier.notices)
            }
        }
        .padding(24)
        .frame(width: 400, alignment: .leading)
        .background(MaxTheme.ColorToken.surface.color)
    }

    private func question(for device: PendingDevice) -> some View {
        let arm = Arm(device: device, epoch: notifier.identityEpoch)
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                MaxRowTile(icon: .smartphone, tint: .textPrimary, size: .mac)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(
                        String(format: String(localized: "Pair “%@”?"), device.name),
                        style: .rowTitle
                    )
                    .accessibilityIdentifier("pairing-prompt-title")
                    if let login = device.tailscaleLogin, !login.isEmpty {
                        MaxTheme.verbatim(
                            String(
                                format: String(localized: "Tailscale reports this login: %@"),
                                login
                            ),
                            style: .rowSubtitle
                        )
                    }
                }
            }
            MaxTheme.text(
                "This device will be able to use Max with your accounts.", style: .rowSubtitle
            )
            if device.proofKey {
                MaxTheme.text(
                    "This device can approve permission changes.", style: .rowSubtitle
                )
            }
            TimelineView(.periodic(from: .now, by: 1)) { context in
                MaxTheme.verbatim(
                    pairingCountdownText(expiresAt: device.expiresAt, now: context.date, locale: locale),
                    style: .caption
                )
            }
            // The arm delay, said out loud: the caption holds its space
            // after the buttons unlock, so nothing jumps.
            MaxTheme.text(
                "The buttons unlock in a moment, so a stray click cannot answer.",
                style: .caption
            )
            .opacity(armed == arm ? 0 : 1)
            .accessibilityHidden(armed == arm)
            .accessibilityIdentifier("pairing-prompt-arming")
            HStack(spacing: 12) {
                Spacer(minLength: 0)
                if notifier.deciding != nil {
                    ProgressView().controlSize(.small)
                }
                Button("Don't pair") { answer(arm, allow: false) }
                    .buttonStyle(MacSecondaryButtonStyle())
                    .accessibilityIdentifier("pairing-prompt-deny")
                Button("Pair") { answer(arm, allow: true) }
                    .buttonStyle(MacPrimaryButtonStyle())
                    .accessibilityIdentifier("pairing-prompt-allow")
            }
            .disabled(notifier.deciding != nil || armed != arm)
        }
        .task(id: arm) {
            armed = nil
            do {
                try await Task.sleep(for: Self.armDelay)
            } catch {
                return
            }
            armed = arm
        }
    }

    private func noticeRows(_ notices: [PairingNotice]) -> some View {
        HStack(alignment: .top, spacing: 12) {
            MaxRowTile(icon: .alert, tint: .textSecondary, size: .mac)
            VStack(alignment: .leading, spacing: 8) {
                ForEach(notices) { notice in
                    MaxTheme.verbatim(notice.text, style: .rowSubtitle)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            Button("OK") { notifier.dismissNotices() }
                .buttonStyle(MacPrimaryButtonStyle())
                .accessibilityIdentifier("pairing-prompt-notice-ok")
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("pairing-prompt-notice")
    }

    private func answer(_ arm: Arm, allow: Bool) {
        Task { await notifier.decide(device: arm.device, epoch: arm.epoch, allow: allow) }
    }
}
