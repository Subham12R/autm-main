import SwiftUI

/// The mascot's colors: a graphite shell (the notch's black) around a vivid screen face.
/// The face color is the user's choice (Settings › General › Appearance); graphite is the default.
struct AgentStyle: Identifiable, Equatable {
    let name: String
    let title: String
    let hue: Double
    let saturation: Double               // 0 = graphite (neutral screen)

    var id: String { name }

    var face: Color {                    // the screen, top
        saturation == 0 ? Color(white: 0.95) : Color(hue: hue, saturation: saturation, brightness: 1)
    }
    var faceDeep: Color {                // the screen, bottom: deeper, never muddy
        saturation == 0 ? Color(white: 0.74)
            : Color(hue: hue, saturation: min(1, saturation + 0.12), brightness: 0.9)
    }
    var shellLit: Color { Color(white: 0.27) }      // head and shoulders, where the light hits
    var shellDeep: Color { Color(white: 0.08) }     // ... and in shade
    var eyeColor: Color { Color(white: 0.08) }      // eyes, mouth, screen marks
    var shine: Color { .white }                     // catchlights, glare

    static let all: [AgentStyle] = [
        .init(name: "graphite", title: "Graphite", hue: 0, saturation: 0),
        .init(name: "orange", title: "Orange", hue: 0.07, saturation: 0.85),
        .init(name: "yellow", title: "Yellow", hue: 0.13, saturation: 0.85),
        .init(name: "green", title: "Green", hue: 0.33, saturation: 0.75),
        .init(name: "mint", title: "Mint", hue: 0.47, saturation: 0.75),
        .init(name: "blue", title: "Blue", hue: 0.58, saturation: 0.8),
        .init(name: "violet", title: "Violet", hue: 0.74, saturation: 0.65),
        .init(name: "pink", title: "Pink", hue: 0.93, saturation: 0.7),
    ]

    static let `default` = all[0]

    /// UserDefaults key for the chosen color's `name`.
    static let storageKey = "AUTMAgentColor"

    static func named(_ name: String) -> AgentStyle {
        all.first { $0.name == name } ?? .default
    }
}
