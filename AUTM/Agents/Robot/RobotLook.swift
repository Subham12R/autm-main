import SwiftUI

/// Which mascot Autm wears: the robot head (default) or the orb. Settings › Appearance › The mascot.
enum Mascot: String, CaseIterable, Identifiable {
    case robot, orb
    var id: String { rawValue }
    var title: String { rawValue.capitalized }

    static let storageKey = "AUTMMascot"
}

/// How the robot looks: its outline, three colors, the antenna, and how fast it moves.
struct RobotLook: Equatable {
    var shape: RobotShapeKind = .hexagon
    var shell = "#2b49a3"
    var trim = "#93a6c8"
    var screen = "#e8f2ff"
    var antenna = true
    var speed = 1.0

    static let `default` = RobotLook()

    static let shapeKey = "AUTMRobotShape", shellKey = "AUTMRobotShell", trimKey = "AUTMRobotTrim"
    static let screenKey = "AUTMRobotScreen", antennaKey = "AUTMRobotAntenna", speedKey = "AUTMRobotSpeed"

    var paint: RobotPaint {
        let d = Self.default
        return RobotPaint(shell: RGB8(hex: shell) ?? RGB8(hex: d.shell)!, trim: RGB8(hex: trim) ?? RGB8(hex: d.trim)!,
                          screen: RGB8(hex: screen) ?? RGB8(hex: d.screen)!)
    }

    // MARK: Presets (the robot-heads playground's)

    struct Swatch: Identifiable {
        let title: String
        let hex: String
        var id: String { hex }
    }

    static let shells: [Swatch] = [
        .init(title: "Cobalt", hex: "#2b49a3"), .init(title: "Brick", hex: "#b23a2e"), .init(title: "Tangerine", hex: "#d9702a"),
        .init(title: "Mustard", hex: "#d6a32c"), .init(title: "Fern", hex: "#3f7f50"), .init(title: "Teal", hex: "#2e7484"),
        .init(title: "Grape", hex: "#5b3fae"), .init(title: "Bubblegum", hex: "#c9538a"), .init(title: "Graphite", hex: "#3a3c43"),
        .init(title: "Porcelain", hex: "#e6e6e8"),
    ]
    static let trims: [Swatch] = [
        .init(title: "Steel", hex: "#93a6c8"), .init(title: "Silver", hex: "#c3c7cf"), .init(title: "Gold", hex: "#c4a25c"),
        .init(title: "Copper", hex: "#b8714d"), .init(title: "Black", hex: "#2a2b30"),
    ]
    static let screens: [Swatch] = [
        .init(title: "White", hex: "#e8f2ff"), .init(title: "Cyan", hex: "#8ce0ff"), .init(title: "Green", hex: "#9cfb98"),
        .init(title: "Amber", hex: "#ffc56a"), .init(title: "Pink", hex: "#f396d2"),
    ]
}

/// How fast every animation runs.
enum RobotSpeed: Double, CaseIterable, Identifiable {
    case half = 0.5, normal = 1, quick = 1.5, double = 2
    var id: Double { rawValue }
    var title: String { self == .half ? "0.5×" : self == .quick ? "1.5×" : "\(Int(rawValue))×" }
}

/// The saved look, kept in UserDefaults; every robot (notch included) follows it.
struct SavedRobotLook: DynamicProperty {
    @AppStorage(RobotLook.shapeKey) var shape = RobotLook.default.shape.rawValue
    @AppStorage(RobotLook.shellKey) var shell = RobotLook.default.shell
    @AppStorage(RobotLook.trimKey) var trim = RobotLook.default.trim
    @AppStorage(RobotLook.screenKey) var screen = RobotLook.default.screen
    @AppStorage(RobotLook.antennaKey) var antenna = RobotLook.default.antenna
    @AppStorage(RobotLook.speedKey) var speed = RobotLook.default.speed

    var value: RobotLook {
        RobotLook(shape: RobotShapeKind(rawValue: shape) ?? .hexagon, shell: shell, trim: trim, screen: screen,
                  antenna: antenna, speed: speed)
    }
}

extension AgentStyle {
    /// The robot's colors in the orb's terms (for Autm's cursor and the Home card's glow).
    static func robot(_ look: RobotLook) -> AgentStyle {
        let p = look.paint
        func color(_ c: RGB8) -> Color { Color(red: c.r / 255, green: c.g / 255, blue: c.b / 255) }
        let shell = RGB8(hex: look.shell) ?? RGB8(hex: RobotLook.default.shell)!
        return AgentStyle(name: "robot", title: "Robot", core: color(p.led), rim: color(shell.mix(.white, 0.2)),
                          deep: color(shell.mix(RGB8(0, 0, 0), 0.7)))
    }

    /// The mascot's palette: the robot's colors, or the chosen orb palette.
    static func current(mascot: Mascot, orb: String, robot: RobotLook) -> AgentStyle {
        mascot == .robot ? .robot(robot) : .named(orb)
    }
}
