import Foundation

/// The effect one choice resolves to in one mode, per `docs/permissions.md`:
/// Inherit uses the saved mode, so Ask Risky asks for the risky four and
/// allows the rest, while Full Auto allows; an explicit Allow, Ask or Block
/// applies in every mode; `invalid` fails closed.
public func policyEffect(
    choice: PolicyChoice, category: PolicyCategoryID, mode: PolicyMode
) -> PolicyEffect {
    switch choice {
    case .allow: return .allow
    case .ask: return .ask
    case .block: return .block
    case .invalid: return .block
    case .inherit:
        switch mode {
        case .fullAuto: return .allow
        case .askRisky: return category.isRisky ? .ask : .allow
        }
    }
}

/// Whether changing one category to `newChoice` would loosen the policy in
/// either mode.
///
/// This mirrors the engine's rule so the app can grey out choices before it
/// sends one. It never decides whether an action runs: the engine does that
/// on its own, from its stored policy.
public func isLoosening(category: PolicyCategory, newChoice: PolicyChoice) -> Bool {
    PolicyMode.allCases.contains { mode in
        let current = policyEffect(choice: category.choice, category: category.id, mode: mode)
        let updated = policyEffect(choice: newChoice, category: category.id, mode: mode)
        return updated.strictness < current.strictness
    }
}

/// The effect a row shows while Never ask is on (task 830): Ask runs as
/// Allow, Block still blocks, and Allow is unchanged. With the mode off
/// the stored effect shows as it is. Presentation only; the engine gate
/// decides what runs.
public func neverAskEffect(_ effect: PolicyEffect, neverAsk: Bool) -> PolicyEffect {
    guard neverAsk else { return effect }
    return effect == .block ? .block : .allow
}

/// Whether a category choice is locked while Never ask is on: only the
/// Block choice stays editable, in both directions, so the owner can
/// guard one thing (or stop guarding it, with the usual proof) without
/// turning the mode off. Every other move waits for the mode to go off,
/// when the stored choices return exactly as shown. The lock is
/// presentation only; the engine still accepts a proof-carrying edit.
public func neverAskLocksChoice(
    from current: PolicyChoice, to newChoice: PolicyChoice, neverAsk: Bool
) -> Bool {
    guard neverAsk, current != newChoice else { return false }
    return current != .block && newChoice != .block
}
