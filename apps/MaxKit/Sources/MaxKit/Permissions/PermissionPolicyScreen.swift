import os
import SwiftUI

/// The Permissions screen's log: a grant-report failure is logged here
/// with its error, never swallowed, while the policy rows still load.
private let policyLogger = Logger(subsystem: "dev.senoldogan.max", category: "Policy")

/// Which surface the Permissions screen is on. The policy rows are the
/// same; the macOS grants below them differ: the Mac offers the System
/// Settings button, the phone only reports and never shows the
/// Automation rows.
public enum PermissionPolicySurface: Sendable {
    case phone
    case mac
}

/// Settings → Permissions, the same screen on iPhone and Mac: the eight
/// policy rows in catalog order, each with what it covers and a menu to
/// change it, one footer that says what Default means, the stored
/// per-site Web rules with their Remove buttons once one exists, then
/// the macOS grant report. The phone lays it out as grouped cards; the
/// Mac as a grouped form, like every other Mac settings pane
/// (`PermissionPolicyScreen+Layout.swift`).
///
/// Tightening sends the PATCH with the current revision and shows the
/// policy the engine answers. Loosening is signed first
/// (`docs/device-proof.md`): a challenge, a Face ID or Touch ID prompt
/// naming the exact category and change, then the PATCH with the
/// proof, retried once on a 403 `needs_device_proof`. A device that
/// cannot sign (no enrolled key, a Mac without Touch ID, a locked
/// Keychain) shows loosening choices disabled with one footnote under
/// the list saying why. A stale revision reloads the policy and says
/// so. iOS adds its settings header and unavailable view around this;
/// the Mac pane connects the client.
public struct PermissionPolicyScreen: View {

    let client: MaxClient
    let surface: PermissionPolicySurface
    /// This device's proof key, for whether loosening can sign at all.
    let keyStore: DeviceProofKeyStore
    /// How a loosening signs its device proof, live against the client
    /// and this device's key, as in chat and schedules.
    let proofFlow: DeviceProofFlow

    @Environment(\.locale) var locale
    @Environment(\.openURL) var openURL
    @State var policy: PermissionPolicy?
    @State var permissions: Permissions?
    /// The names of the apps behind the Automation rows, on the Mac.
    @State var appNames: [String: String] = [:]
    @State var failure: String?
    @State var isLoading = false
    @State var notice: String?
    @State var changing: PolicyCategoryID?
    /// The version answer `load()` read; removing a site rule is
    /// guarded by its `always_allow_site` feature (task 246).
    @State var engine: VersionOut?
    /// The site rule whose removal is on its way, if any.
    @State var removing: SiteRule?
    /// The grant row whose system prompt is up (Mac only, task 870).
    @State var askingRowID: String?
    /// Whether loosening choices are enabled, read on load and after a
    /// failed change: a deleted dead key disables them again.
    @State var availability: PolicyLooseningAvailability = .unavailable
    /// The Never ask confirmation sheet is up (task 830).
    @State var confirmingNeverAsk = false
    /// A Never ask toggle is on its way; the switch and rows wait.
    @State var changingNeverAsk = false

    public init(client: MaxClient, surface: PermissionPolicySurface) {
        self.client = client
        self.surface = surface
        let keyStore = DeviceProofKeyStore()
        self.keyStore = keyStore
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: keyStore)
    }

    public var body: some View {
        content
            .task { await load() }
            .sheet(isPresented: $confirmingNeverAsk) {
                neverAskConfirmationSheet
            }
            .accessibilityIdentifier("permission-policy-settings")
    }

    @ViewBuilder
    private var content: some View {
        if let policy {
            loadedLayout(policy)
        } else if let failure {
            failureLayout(failure)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityLabel(policySentence("Loading permissions", locale: locale))
        }
    }

    /// The sentence under the list while loosening choices are
    /// disabled: the section 5 words for why this device cannot sign.
    var looseningFootnote: String? {
        guard let policy, policyHasDisabledLoosening(policy, availability: availability)
        else { return nil }
        return policyLooseningFootnote(availability: availability, locale: locale)
    }

    /// The line under one row's title that says what the row covers.
    func detail(for category: PolicyCategory) -> String? {
        policyCategoryDetail(category.id, locale: locale)
    }

    /// The warnings under the detail: the unreadable repair line, or the
    /// Accessibility warning on Mac control.
    func warnings(for category: PolicyCategory) -> [String] {
        var lines: [String] = []
        if category.choice == .invalid {
            lines.append(policyInvalidMessage(locale: locale))
        }
        if category.id == .desktopControl,
            policyShowsAccessibilityWarning(policy: policy, permissions: permissions)
        {
            lines.append(policyAccessibilityOffMessage(locale: locale))
        }
        return lines
    }

    /// Re-reads whether this device can sign a loosening right now.
    func refreshAvailability() {
        availability = policyLooseningAvailability(
            surface: surface,
            keyPresence: keyStore.keyPresence(),
            biometricsAvailable: keyStore.biometricsAvailable()
        )
    }

    /// The owner's words for a failed call: the Mac talks to Max on the
    /// same Mac, the phone to a Mac somewhere else.
    func failureText(for error: Error) -> String {
        switch surface {
        case .mac: return localEngineErrorText(for: error)
        case .phone: return ownerFacingErrorText(for: error)
        }
    }

    // MARK: - Loading and changing

    /// Shows an answered policy and records it, with its revision,
    /// for the composer's Never ask pill (task 933). Every answered
    /// policy goes through here.
    func adopt(_ answered: PermissionPolicy) {
        policy = answered
        NeverAskIndicatorStore.shared.record(answered, client: client)
    }

    func load() async {
        guard !isLoading else { return }
        // This screen's client is the current pairing; binding
        // first means a replaced client's late answer cannot
        // verify this one's pill (task 937).
        NeverAskIndicatorStore.shared.bind(to: client)
        isLoading = true
        defer { isLoading = false }
        refreshAvailability()
        do {
            adopt(try await client.policy())
            failure = nil
        } catch {
            if !Task.isCancelled {
                // Unverified until a read answers: pill says checking.
                NeverAskIndicatorStore.shared.recordFailure(client: client)
                failure = failureText(for: error)
            }
        }
        // The version answer is read on its own too: without it the
        // policy rows still load, and a removal reads it then.
        do {
            engine = try await client.serverInfo()
        } catch {
            policyLogger.warning(
                "Could not read the engine version: \(String(describing: error), privacy: .public)"
            )
        }
        // The grant report is read on its own: a failure there never hides
        // the policy rows, it only leaves the grants section out. The
        // failure is logged with its error instead of swallowed.
        do {
            let report = try await client.permissions()
            permissions = report
            #if os(macOS)
            appNames = installedAppNames(bundleIDs: report.automation.map(\.bundleID))
            #endif
        } catch {
            policyLogger.warning(
                "Could not read the grant report: \(String(describing: error), privacy: .public)"
            )
        }
    }

    func change(
        _ category: PolicyCategory, to choice: PolicyChoice, revision: Int
    ) async {
        guard choice != category.choice, changing == nil, removing == nil,
            !changingNeverAsk,
            !neverAskLocksChoice(
                from: category.choice, to: choice, neverAsk: policy?.neverAsk ?? false
            )
        else { return }
        changing = category.id
        defer { changing = nil }
        do {
            if isLoosening(category: category, newChoice: choice) {
                adopt(try await loosen(category, to: choice, revision: revision))
            } else {
                adopt(try await client.setPolicyChoice(
                    choice, for: category.id, revision: revision, proof: nil
                ))
            }
            notice = nil
        } catch let error as MaxClientError {
            await handleChangeFailure(error)
        } catch let failure as DeviceProofFailure {
            // The prompt or the key stopped it; nothing was sent, or the
            // engine refused the proof twice. A dead key deleted on the
            // way out disables loosening again.
            refreshAvailability()
            notice = looseningFailureText(for: failure, locale: locale)
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    /// Removes one stored per-site Web rule at the current revision.
    /// Removal only tightens, so it sends no proof; the engine answers
    /// the whole policy, and a stale revision or a rule another device
    /// already removed reloads it and says so.
    func remove(_ rule: SiteRule, revision: Int) async {
        guard removing == nil, changing == nil, !changingNeverAsk else { return }
        removing = rule
        defer { removing = nil }
        do {
            let engine = try await loadedEngine()
            adopt(try await client.removeSiteRule(rule, revision: revision, engine: engine))
            notice = nil
        } catch is EngineCapabilityMissing {
            notice = policySiteRuleRemoveUnavailableMessage(locale: locale)
        } catch let error as MaxClientError {
            await handleChangeFailure(error)
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
    }

    /// Asks macOS for one grant from its Mac row (task 870), then
    /// opens the pane when a switch still needs flipping there. An
    /// engine too old for the kind sends nothing; the pane is the way.
    /// The phone never calls this; its grant rows stay status-only.
    func askGrant(_ row: PermissionRow, kind: PermissionRequestKind) async {
        guard surface == .mac, askingRowID == nil else { return }
        askingRowID = row.id
        defer { askingRowID = nil }
        let bundleID = automationBundleID(forRowID: row.id)
        var after: PermissionState?
        do {
            // Fresh, so an engine updated since load can be asked.
            let engine = try await client.serverInfo()
            self.engine = engine
            let report = try await client.requestPermission(
                kind, bundleID: bundleID, engine: engine
            )
            permissions = report
            #if os(macOS)
            appNames = installedAppNames(bundleIDs: report.automation.map(\.bundleID))
            #endif
            after = report.reportedStatus(for: kind, bundleID: bundleID)
        } catch is EngineCapabilityMissing {
            // Too old for this kind: nothing was sent, the pane opens.
        } catch {
            if !Task.isCancelled {
                notice = failureText(for: error)
            }
        }
        if permissionAskOpensSettings(kind: kind, statusAfterAsk: after),
            let url = row.pane.settingsURL
        {
            openURL(url)
        }
    }

    /// The version answer `load()` read, read now when that read
    /// failed or listed no `always_allow_site` (the engine may have
    /// updated since); a guarded route is never called without it.
    private func loadedEngine() async throws -> VersionOut {
        if let engine, engine.supports(.alwaysAllowSite) { return engine }
        let info = try await client.serverInfo()
        engine = info
        return info
    }

    /// One signed loosening: the proof binds this category, the stored
    /// choice, the chosen choice and the current revision, and the
    /// prompt names exactly that change. The menu only offers it when
    /// this device can sign; the guard keeps a stale menu honest.
    private func loosen(
        _ category: PolicyCategory, to choice: PolicyChoice, revision: Int
    ) async throws -> PermissionPolicy {
        refreshAvailability()
        guard availability == .canSign,
            let old = category.choice.wireValue, let new = choice.wireValue
        else {
            let failure: DeviceProofFailure
            switch availability {
            case .deviceLocked:
                failure = .deviceLocked
            case .touchIDUnavailable, .unavailable:
                failure = .notAvailable
            case .canSign, .unenrolled:
                failure = .unenrolled
            }
            throw failure
        }
        return try await proofFlow.loosening(
            target: .policy(category: category.id.rawValue),
            purpose: .policy,
            old: old,
            new: new,
            revision: revision,
            reason: policyLooseningPromptReason(
                category: category.id, from: category.choice, to: choice,
                locale: locale
            ),
            send: { [client] proof in
                try await client.setPolicyChoice(
                    choice, for: category.id, revision: revision, proof: proof
                )
            }
        )
    }

    func handleChangeFailure(_ error: MaxClientError) async {
        guard case .policy(let refusal) = error else {
            notice = failureText(for: error)
            return
        }
        if policyRefusalReloads(refusal.reason) {
            if let latest = try? await client.policy() {
                adopt(latest)
                notice = policyStaleRevisionMessage(locale: locale)
            } else {
                NeverAskIndicatorStore.shared.recordFailure(client: client)
                notice = failureText(for: error)
            }
            return
        }
        switch refusal.reason {
        case .needsDeviceProof:
            // The footnote already says this when a loosening choice is
            // disabled; only add the sentence when it is not on screen.
            refreshAvailability()
            if looseningFootnote != nil {
                notice = nil
            } else {
                notice = policyLooseningFootnote(availability: availability, locale: locale)
                    ?? deviceProofFailureText(.challengeInvalid, locale: locale)
            }
        case .staleRevision, .unknownCategory, .unknownChoice, .preconditionRequired,
            .needsDeviceKey, .unknownSiteRule, .unexpected:
            notice = failureText(for: error)
        }
    }
}
