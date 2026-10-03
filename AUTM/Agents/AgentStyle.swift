import SwiftUI

struct AgentStyle: Identifiable {
    let id = UUID()
    let name: String
    let color: Color
    let radii: [Double]
    var eyeColor: Color = .white

    static let all: [AgentStyle] = [
        .init(name: "white",  color: .white, radii: [1.0, 0.92, 0.98, 0.88, 1.0, 0.9, 0.97, 0.9], eyeColor: .black),
        .init(name: "pink",   color: Color(red: 0.93, green: 0.27, blue: 0.51), radii: [1.0, 0.92, 0.98, 0.88, 1.0, 0.9, 0.97, 0.9]),
        .init(name: "green",  color: Color(red: 0.27, green: 0.72, blue: 0.40), radii: [0.95, 1.0, 0.86, 1.0, 0.92, 1.0, 0.86, 1.0]),
        .init(name: "violet", color: Color(red: 0.43, green: 0.30, blue: 0.95), radii: [1.0, 0.85, 0.95, 0.8, 1.0, 0.88, 0.96, 0.82]),
        .init(name: "orange", color: Color(red: 0.93, green: 0.40, blue: 0.12), radii: [1.0, 0.94, 1.0, 0.94, 1.0, 0.94, 1.0, 0.94]),
    ]
}
