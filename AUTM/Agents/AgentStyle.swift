import SwiftUI

/// The orb's palette: a hot core, the rim and clouds, and the deep color at its edge.
/// Chosen in Settings › General › Appearance; Nebula (white core, blue-violet rim) is the default.
struct AgentStyle: Identifiable, Equatable {
    let name: String
    let title: String
    let core: Color
    let rim: Color
    let deep: Color

    var id: String { name }

    /// The color that stands for this palette (swatch rings, accents).
    var face: Color { rim }

    static let all: [AgentStyle] = [
        .init(name: "nebula", title: "Nebula", core: Color(red: 0.96, green: 0.97, blue: 1.0),
              rim: Color(red: 0.44, green: 0.52, blue: 1.0), deep: Color(red: 0.07, green: 0.06, blue: 0.22)),
        .init(name: "aurora", title: "Aurora", core: Color(red: 0.86, green: 1.0, blue: 0.96),
              rim: Color(red: 0.16, green: 0.86, blue: 0.72), deep: Color(red: 0.03, green: 0.12, blue: 0.2)),
        .init(name: "ember", title: "Ember", core: Color(red: 1.0, green: 0.95, blue: 0.82),
              rim: Color(red: 1.0, green: 0.5, blue: 0.16), deep: Color(red: 0.2, green: 0.04, blue: 0.03)),
        .init(name: "rose", title: "Rose", core: Color(red: 1.0, green: 0.92, blue: 0.96),
              rim: Color(red: 1.0, green: 0.36, blue: 0.62), deep: Color(red: 0.2, green: 0.03, blue: 0.12)),
        .init(name: "violet", title: "Violet", core: Color(red: 0.97, green: 0.93, blue: 1.0),
              rim: Color(red: 0.66, green: 0.42, blue: 1.0), deep: Color(red: 0.12, green: 0.04, blue: 0.24)),
        .init(name: "solar", title: "Solar", core: Color(red: 1.0, green: 1.0, blue: 0.9),
              rim: Color(red: 1.0, green: 0.8, blue: 0.2), deep: Color(red: 0.2, green: 0.1, blue: 0.0)),
        .init(name: "ice", title: "Ice", core: .white,
              rim: Color(red: 0.55, green: 0.85, blue: 1.0), deep: Color(red: 0.04, green: 0.1, blue: 0.18)),
        .init(name: "mono", title: "Mono", core: .white,
              rim: Color(white: 0.7), deep: Color(white: 0.06)),
    ]

    static let `default` = all[0]

    /// Alarm tint (failed tasks): the same orb, gone rose.
    static let alarm = AgentStyle(name: "alarm", title: "Alarm", core: Color(red: 1.0, green: 0.9, blue: 0.9),
                                  rim: Color(red: 1.0, green: 0.3, blue: 0.36), deep: Color(red: 0.22, green: 0.02, blue: 0.05))

    /// UserDefaults key for the chosen palette's `name`.
    static let storageKey = "AUTMAgentColor"

    static func named(_ name: String) -> AgentStyle {
        all.first { $0.name == name } ?? .default
    }
}
