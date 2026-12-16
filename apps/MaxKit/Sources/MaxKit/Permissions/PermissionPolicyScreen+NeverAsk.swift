import SwiftUI

/// The Never ask switch at the top of Permissions (task 830), the same
/// on iPhone and Mac: turning it on takes the confirmation sheet, then
/// the device proof over `policy:never_ask`; turning it off is instant,
/// with no sheet and no proof, because it only tightens. While it is on
/// the rows below lock to Block-only edits and non-Block rows dim
/// (`PermissionPolicyScreen+Layout.swift`); the stored choices never
/// change, so turning it off restores them exactly as shown.
extension PermissionPolicyScreen {

    /// Whether the switch shows at all: only for an engine that has the
    /// route, unless the mode is already on, when turning it off must
    /// stay reachable even if the version read failed.
    var showsNeverAskSwitch: Bool {
        policy?.neverAsk == true || engine?.supports(.neverAsk) == true
    }

    /// Whether one row dims while the mode is on. A Block row never
    /// dims, and neither does an unreadable row, which resolves to
    /// Block and still offers its repair.
    func neverAskDims(_ category: PolicyCategory) -> Bool {
        policy?.neverAsk == true && category.choice != .block
            && category.choice != .invalid
    }

    /// The switch row both layouts place above the eight rows.
    func neverAskRow(_ policy: PermissionPolicy) -> some View {
        Toggle(
            isOn: Binding(
                get: { policy.neverAsk },
                set: { wantsOn in
                    if wantsOn {
                        requestNeverAskOn()
                    } else {
                        Task { await setNeverAsk(false) }
                    }
                }
            )
        ) {
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(neverAskTitle(locale: locale), style: .body)
                MaxTheme.verbatim(neverAskDetail(locale: locale), style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                if !policy.neverAsk, availability == .touchIDUnavailable {
                    MaxTheme.verbatim(neverAskMacUnavailableMessage(locale: locale), style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("policy-never-ask-mac-unavailable")
                }
            }
        }
        .toggleStyle(.maxSwitch)
        .disabled(changingNeverAsk || changing != nil || removing != nil)
        .accessibilityIdentifier("policy-never-ask-toggle-\(policy.neverAsk ? "on" : "off")")
    }

    /// The one-time confirmation before turning the mode on: what stops
    /// asking, that Block still blocks, that actions already waiting
    /// for approval may continue at once, and that turning it off later
    /// restores the rows without undoing anything already done.
    var neverAskConfirmationSheet: some View {
        VStack(alignment: .leading, spacing: 16) {
            MaxTheme.verbatim(neverAskConfirmTitle(locale: locale), style: .sheetTitle)
            MaxTheme.verbatim(neverAskConfirmBody(locale: locale), style: .body)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                Spacer()
                Button {
                    confirmingNeverAsk = false
                } label: {
                    Text(localized("Cancel", table: "Shared"))
                }
                .keyboardShortcut(.cancelAction)
                .accessibilityIdentifier("policy-never-ask-cancel")
                Button(role: .destructive) {
                    confirmingNeverAsk = false
                    Task { await setNeverAsk(true) }
                } label: {
                    Text(verbatim: neverAskTurnOnLabel(locale: locale))
                }
                .keyboardShortcut(.defaultAction)
                .accessibilityIdentifier("policy-never-ask-confirm")
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .presentationDetents([.medium])
        .accessibilityIdentifier("policy-never-ask-confirmation")
    }

    /// A tap toward on: the sheet first, unless this device cannot
    /// sign the proof, when the switch explains instead of failing
    /// with `needs_device_proof` (a Mac without Touch ID routes to
    /// the iPhone, per `docs/never-ask.md`).
    private func requestNeverAskOn() {
        refreshAvailability()
        guard availability == .canSign else {
            notice = availability == .touchIDUnavailable
                ? neverAskMacUnavailableMessage(locale: locale)
                : policyLooseningFootnote(availability: availability, locale: locale)
            return
        }
        confirmingNeverAsk = true
    }

    /// Turns the mode on (signed) or off (instant); `adopt` moves
    /// the pill at once. A failed toggle may have landed without
    /// its answer, so it leaves the pill checking.
    func setNeverAsk(_ enabled: Bool) async {
        guard let policy, policy.neverAsk != enabled, !changingNeverAsk,
            changing == nil, removing == nil
        else { return }
        changingNeverAsk = true
        defer { changingNeverAsk = false }
        do {
            let engine = try await neverAskEngine()
            if enabled {
                adopt(try await proofFlow.loosening(
                    target: .neverAsk, purpose: .policy,
                    old: "off", new: "on", revision: policy.revision,
                    reason: neverAskConfirmTitle(locale: locale),
                    send: { [client] proof in
                        try await client.setNeverAsk(
                            true, revision: policy.revision, proof: proof, engine: engine
                        )
                    }
                ))
            } else {
                adopt(try await client.setNeverAsk(
                    false, revision: policy.revision, proof: nil, engine: engine
                ))
            }
            notice = nil
        } catch let error as MaxClientError {
            NeverAskIndicatorStore.shared.recordFailure(endpoint: client.endpoint)
            await handleChangeFailure(error)
        } catch let failure as DeviceProofFailure {
            NeverAskIndicatorStore.shared.recordFailure(endpoint: client.endpoint)
            refreshAvailability()
            notice = looseningFailureText(for: failure, locale: locale)
        } catch let missing as EngineCapabilityMissing {
            NeverAskIndicatorStore.shared.recordFailure(endpoint: client.endpoint)
            // The switch only shows for an engine with the route, so
            // this is an engine that lost it between load and tap.
            notice = failureText(for: missing)
        } catch {
            if !Task.isCancelled {
                NeverAskIndicatorStore.shared.recordFailure(endpoint: client.endpoint)
                notice = failureText(for: error)
            }
        }
    }

    /// The version answer for the guarded route, read now when the
    /// loaded one lacks the feature (the engine may have updated).
    private func neverAskEngine() async throws -> VersionOut {
        if let engine, engine.supports(.neverAsk) { return engine }
        let info = try await client.serverInfo()
        engine = info
        return info
    }
}
