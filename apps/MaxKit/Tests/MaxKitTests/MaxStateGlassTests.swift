import XCTest
@testable import MaxKit

/// The soft active/inactive state glass (task 873, `docs/design/color.md`):
/// a translucent sage wash with a specular rim while active, an airier
/// neutral wash while inactive, words and dots that keep their contrast,
/// and a softened switch track.
final class MaxStateGlassTests: XCTestCase {

    func testActiveStateIsASageWashWithASpecularRim() {
        let style = MaxStateGlass.style(active: true)
        XCTAssertEqual(style.wash, .statusGreen)
        XCTAssertEqual(style.rim, .statusGreen)
        XCTAssertEqual(style.dot, .statusGreen)
        XCTAssertEqual(style.text, .textPrimary)
        // The wash stays inside the directive's 12–34% band: translucent,
        // never a harsh solid fill.
        XCTAssertGreaterThanOrEqual(style.washOpacity, 0.12)
        XCTAssertLessThanOrEqual(style.washOpacity, 0.34)
        // The rim is the same hue, stronger than the wash.
        XCTAssertGreaterThan(style.rimOpacity, style.washOpacity)
        XCTAssertLessThan(style.rimOpacity, 1)
    }

    func testInactiveStateIsAnAirierNeutralWash() {
        let active = MaxStateGlass.style(active: true)
        let inactive = MaxStateGlass.style(active: false)
        XCTAssertEqual(inactive.wash, .textSecondary)
        XCTAssertEqual(inactive.rim, .textSecondary)
        XCTAssertEqual(inactive.dot, .textTertiary)
        XCTAssertEqual(inactive.text, .textSecondary)
        // "Off" recedes: a weaker wash and rim than "on".
        XCTAssertLessThan(inactive.washOpacity, active.washOpacity)
        XCTAssertLessThan(inactive.rimOpacity, active.rimOpacity)
        XCTAssertGreaterThan(inactive.washOpacity, 0)
    }

    /// The words on the wash clear 4.5:1 on the surfaces the capsule sits
    /// on, in both appearances and both states.
    func testStateWordsClearAAOnTheSurfaces() {
        let grounds: [MaxTheme.ColorToken] = [.background, .surface]
        for active in [true, false] {
            let text = MaxStateGlass.style(active: active).text
            for ground in grounds {
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text.pair.light, ground.pair.light), 4.5,
                    "\(text) on \(ground), light, active=\(active)"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(text.pair.dark, ground.pair.dark), 4.5,
                    "\(text) on \(ground), dark, active=\(active)"
                )
            }
        }
    }

    /// The active dot is read at a glance, so it keeps the full-strength
    /// token that clears 3:1 on both surfaces.
    func testActiveDotClearsThreeToOne() {
        let dot = MaxStateGlass.style(active: true).dot
        for ground in [MaxTheme.ColorToken.background, .surface] {
            XCTAssertGreaterThanOrEqual(
                MaxContrast.ratio(dot.pair.light, ground.pair.light), 3,
                "\(dot) on \(ground), light"
            )
            XCTAssertGreaterThanOrEqual(
                MaxContrast.ratio(dot.pair.dark, ground.pair.dark), 3,
                "\(dot) on \(ground), dark"
            )
        }
    }

    /// The badge sites of slice 3 (the approvals "×N" count, the schedule
    /// weekday chips) keep `textPrimary` words: on the wash blended over
    /// every ground those capsules sit on, the words clear 4.5:1 in both
    /// states and appearances, where `textSecondary` on the blended
    /// inactive wash would not.
    func testBadgeWordsClearAAOnTheBlendedWash() {
        let grounds: [MaxTheme.ColorToken] = [.background, .surface, .groupedSurface]
        let words = MaxTheme.ColorToken.textPrimary.pair
        for active in [true, false] {
            let style = MaxStateGlass.style(active: active)
            for ground in grounds {
                for (wash, base, text) in [
                    (style.wash.pair.light, ground.pair.light, words.light),
                    (style.wash.pair.dark, ground.pair.dark, words.dark),
                ] {
                    let blended = Self.blended(wash, over: base, opacity: style.washOpacity)
                    XCTAssertGreaterThanOrEqual(
                        MaxContrast.ratio(text, blended), 4.5,
                        "\(ground), active=\(active)")
                }
            }
        }
    }

    /// The selected segment's pill is a translucent neutral wash in
    /// the directive's band with a stronger specular rim, never the
    /// flat muted fill it replaces (task 873 slice 2).
    func testSelectionPillIsATranslucentWashWithASpecularRim() {
        XCTAssertGreaterThanOrEqual(MaxStateGlass.selectionWashOpacity, 0.12)
        XCTAssertLessThanOrEqual(MaxStateGlass.selectionWashOpacity, 0.34)
        XCTAssertGreaterThan(
            MaxStateGlass.selectionRimOpacity, MaxStateGlass.selectionWashOpacity
        )
        XCTAssertLessThan(MaxStateGlass.selectionRimOpacity, 1)
    }

    /// The selected words (`textPrimary`) clear 4.5:1 on the pill's
    /// blended wash over both grounds, in both appearances; the
    /// unselected words (`textSecondary`) clear it on the grounds
    /// themselves, where no pill sits.
    func testSegmentWordsClearAAOnTheSelectionPill() {
        for ground in [MaxTheme.ColorToken.background, .surface] {
            for dark in [false, true] {
                let groundHex = dark ? ground.pair.dark : ground.pair.light
                let inkHex = dark
                    ? MaxTheme.ColorToken.textPrimary.pair.dark
                    : MaxTheme.ColorToken.textPrimary.pair.light
                let g = MaxHex.components(groundHex)
                let ink = MaxHex.components(inkHex)
                let a = MaxStateGlass.selectionWashOpacity
                let blended = MaxHex.string(
                    red: ink.red * a + g.red * (1 - a),
                    green: ink.green * a + g.green * (1 - a),
                    blue: ink.blue * a + g.blue * (1 - a)
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(inkHex, blended), 4.5,
                    "selected on \(ground), dark=\(dark)"
                )
                let quietHex = dark
                    ? MaxTheme.ColorToken.textSecondary.pair.dark
                    : MaxTheme.ColorToken.textSecondary.pair.light
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(quietHex, groundHex), 4.5,
                    "unselected on \(ground), dark=\(dark)"
                )
            }
        }
    }

    /// One hex color at `opacity` over another, as the wash renders.
    private static func blended(_ hex: String, over ground: String, opacity: Double) -> String {
        let top = MaxHex.components(hex)
        let bottom = MaxHex.components(ground)
        func mix(_ a: Double, _ b: Double) -> Double { a * opacity + b * (1 - opacity) }
        return MaxHex.string(
            red: mix(top.red, bottom.red),
            green: mix(top.green, bottom.green),
            blue: mix(top.blue, bottom.blue))
    }

    /// The switch track is softened below the saturated fill, but stays
    /// strong enough for the white knob to read on it.
    func testSwitchTrackIsSoftenedButPresent() {
        XCTAssertLessThan(MaxStateGlass.switchTrackOpacity, 1)
        XCTAssertGreaterThanOrEqual(MaxStateGlass.switchTrackOpacity, 0.4)
    }
}
