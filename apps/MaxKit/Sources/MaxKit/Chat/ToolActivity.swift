import Foundation

/// A short, display-only description of a tool call. Never stores raw arguments.
public struct ToolActivity: Equatable, Sendable {
    public enum Surface: Hashable, Sendable {
        case browser
        case desktop
    }

    public let title: String
    public let detail: String?
    public let surface: Surface
    public let stepCount: Int
}

public struct ChatToolStep: Identifiable, Equatable, Sendable {
    public let id: String
    public let activity: ToolActivity
}

private struct Destination: Decodable {
    let url: String?
    let app: String?
}

private struct Act: Decodable {
    struct Step: Decodable {
        let action: String?
        let name: String?
        let label: String?
        let app: String?
    }

    let steps: [Step]
}

private func decoded<T: Decodable>(_ type: T.Type, from json: String?) -> T? {
    guard let json, json.utf8.count <= 64 * 1024 else { return nil }
    return try? JSONDecoder().decode(type, from: Data(json.utf8))
}

/// Describes known tools without showing a page path, refs or typed text.
public func toolActivity(name: String, argumentsJSON: String?) -> ToolActivity? {
    switch name {
    case "browser_navigate":
        let target = decoded(Destination.self, from: argumentsJSON)
        let host = webHost(target?.url)
        return caption(
            host.map { String(localized: "Opening \($0)", bundle: .module) }
                ?? String(localized: "Opening a page", bundle: .module),
            .browser, steps: 1
        )
    case "browser_look":
        return caption(String(localized: "Reading the page", bundle: .module), .browser, steps: 1)
    case "browser_act":
        let steps = decoded(Act.self, from: argumentsJSON)?.steps.prefix(10) ?? []
        let label = steps.lazy
            .filter { $0.action == "click" }
            .compactMap { displayLabel($0.name) ?? displayLabel($0.label) }
            .first
        let title = label.map { String(localized: "Clicking “\($0)”", bundle: .module) }
            ?? String(localized: "Working in the browser", bundle: .module)
        return caption(title, .browser, steps: max(1, steps.count))
    case "desktop_look":
        let app = decoded(Destination.self, from: argumentsJSON)?.app
        return caption(appLabel(app), .desktop, steps: 1)
    case "desktop_act":
        let steps = decoded(Act.self, from: argumentsJSON)?.steps.prefix(25) ?? []
        let app = steps.first(where: { $0.action == "focus" })?.app
        return caption(appLabel(app), .desktop, steps: max(1, steps.count))
    default:
        return nil
    }
}

/// The completed run's single caption; no caption until the run stops.
public func toolActivitySummary(_ steps: [ChatToolStep], isRunning: Bool) -> String? {
    guard !isRunning, !steps.isEmpty else { return nil }
    let surfaces = Set(steps.map(\.activity.surface))
    let used: String
    if surfaces.contains(.browser) && surfaces.contains(.desktop) {
        used = String(localized: "Used the browser and Mac", bundle: .module)
    } else {
        used = surfaces.contains(.browser)
            ? String(localized: "Used the browser", bundle: .module)
            : String(localized: "Used the Mac", bundle: .module)
    }
    let count = steps.reduce(0) { $0 + $1.activity.stepCount }
    return "\(used) · \(stepLabel(count))"
}

private func caption(_ title: String, _ surface: ToolActivity.Surface, steps: Int) -> ToolActivity {
    ToolActivity(title: title, detail: steps > 1 ? stepLabel(steps) : nil, surface: surface, stepCount: steps)
}

private func stepLabel(_ count: Int) -> String {
    String(localized: "\(count) steps", bundle: .module)
}

private func webHost(_ raw: String?) -> String? {
    guard let raw, let url = URLComponents(string: raw),
        let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
        let host = url.host?.lowercased(), !host.isEmpty
    else { return nil }
    // A decoded malformed host can contain path or username characters.
    let safe = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyz0123456789.-:[]")
    guard host.unicodeScalars.allSatisfy({ safe.contains($0) }) else { return nil }
    return host
}

private func appLabel(_ raw: String?) -> String {
    guard let raw, !raw.contains("/"), !raw.contains("\\"), !raw.contains(":") else {
        return String(localized: "Using the Mac", bundle: .module)
    }
    let components = raw.split(separator: ".")
    let prefixes = ["com", "org", "net", "io", "dev"]
    let isBundle = components.count >= 3 && components.first.map { prefixes.contains(String($0)) } == true
    let name = isBundle ? String(components.last ?? "") : raw
    let label = name == "finder" && isBundle
        ? String(localized: "Finder", bundle: .module) : displayLabel(name)
    return label.map { String(localized: "Using \($0)", bundle: .module) }
        ?? String(localized: "Using the Mac", bundle: .module)
}

private func displayLabel(_ raw: String?) -> String? {
    guard let raw else { return nil }
    var cleaned = ""
    for scalar in raw.unicodeScalars {
        if CharacterSet.whitespacesAndNewlines.contains(scalar) {
            cleaned.append(" ")
        } else if scalar.properties.generalCategory != .control
            && scalar.properties.generalCategory != .format
        {
            cleaned.unicodeScalars.append(scalar)
        }
    }
    let label = cleaned.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    guard !label.isEmpty else { return nil }
    return label.count > 60 ? String(label.prefix(59)) + "…" : label
}
