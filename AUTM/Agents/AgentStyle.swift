import SwiftUI

/// The mascot's palette: one hue, every color a tint or shade of it (monochromatic).
/// A lit screen face in a shell nearly as dark as the notch it lives in; saturation 0 is grayscale.
struct AgentStyle: Identifiable {
    let id = UUID()
    let name: String
    let hue: Double
    var saturation: Double = 1

    private func tone(_ s: Double, _ b: Double) -> Color {
        Color(hue: hue, saturation: s * saturation, brightness: b)
    }

    var face: Color { tone(0.80, 0.99) }          // the screen, top
    var faceDeep: Color { tone(0.92, 0.80) }      // the screen, bottom
    var shellLit: Color { tone(0.60, 0.30) }      // head and shoulders, where the light hits
    var shellDeep: Color { tone(0.70, 0.12) }     // ... and in shade
    var eyeColor: Color { tone(0.80, 0.16) }      // eyes, mouth, screen marks
    var shine: Color { tone(0.25, 1.00) }         // highlights

    static let all: [AgentStyle] = [
        .init(name: "orange", hue: 0.075),
        .init(name: "graphite", hue: 0.075, saturation: 0),
        .init(name: "pink", hue: 0.93),
        .init(name: "green", hue: 0.38),
        .init(name: "violet", hue: 0.72),
    ]
}
