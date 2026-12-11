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
