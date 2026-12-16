import SwiftUI

/// The run status line's dress (task 902): white on the glass while a
/// run works, with a left-to-right shimmer sweep across the words.
///
/// White cannot read on the light glass (the light `surface` under it
/// is white itself, 1:1), so the light appearance takes the on-glass
/// `textPrimary` ink instead and the dark appearance the white the
/// owner asked for; both clear 4.5:1 on `surface` and `background`,
/// dimmed base included. The sweep is a second copy of the label
/// under a moving gradient mask, so only this label's layer redraws,
/// never the transcript around it. It runs only while the run is
/// active — the label leaves with the status line when the run ends —
/// and Reduce Motion gets the same words, static at full strength.
public enum RunStatusShimmer {

    /// The status words on the glass: `textPrimary` in light, white
    /// (`cardText`) in dark.
    public static var colorPair: MaxTheme.ColorPair {
        MaxTheme.ColorPair(
            light: MaxTheme.ColorToken.textPrimary.pair.light,
            dark: MaxTheme.ColorToken.cardText.pair.dark
        )
    }

    /// Whether the sweep animates: only an active run, and never
    /// under Reduce Motion. Pure, so the tests cover it.
    public static func animates(isRunActive: Bool, reduceMotion: Bool) -> Bool {
        isRunActive && !reduceMotion
    }

    /// The base copy's strength: dimmed while the sweep passes over
    /// it at full strength, full when nothing animates.
    public static func baseOpacity(animates: Bool) -> Double {
        animates ? 0.7 : 1
    }
}

/// The status words with the shimmer sweep, shared by the iPhone name
/// pill's caption and the Mac status pill so the two never drift.
public struct RunStatusText: View {
    let text: String
    let style: MaxTheme.TextStyle
    let isRunActive: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// The sweep band's centre, in the label's own width: it starts
    /// off the left edge and ends off the right, then repeats.
    @State private var sweep: CGFloat = -0.5

    public init(text: String, style: MaxTheme.TextStyle, isRunActive: Bool) {
        self.text = text
        self.style = style
        self.isRunActive = isRunActive
    }

    private var animates: Bool {
        RunStatusShimmer.animates(isRunActive: isRunActive, reduceMotion: reduceMotion)
    }

    public var body: some View {
        label
            .opacity(RunStatusShimmer.baseOpacity(animates: animates))
            .overlay {
                if animates {
                    label.mask {
                        LinearGradient(
                            colors: [.clear, .white, .clear],
                            startPoint: UnitPoint(x: sweep - 0.4, y: 0.5),
                            endPoint: UnitPoint(x: sweep + 0.4, y: 0.5)
                        )
                    }
                    .accessibilityHidden(true)
                }
            }
            .accessibilityIdentifier("run-status-label")
            .onAppear { startSweep() }
            .onChange(of: animates) { startSweep() }
    }

    private var label: some View {
        Text(verbatim: text)
            .font(style.font)
            .foregroundStyle(Color(pair: RunStatusShimmer.colorPair))
            .lineLimit(1)
            .truncationMode(.middle)
    }

    /// One sweep across the words, repeating while the label shows.
    /// When the sweep stops (the run ended, Reduce Motion came on)
    /// the band parks off the left edge with no animation, so no
    /// redraw outlives the run.
    private func startSweep() {
        guard animates else {
            withAnimation(nil) { sweep = -0.5 }
            return
        }
        sweep = -0.5
        withAnimation(.linear(duration: 1.6).repeatForever(autoreverses: false)) {
            sweep = 1.5
        }
    }
}
