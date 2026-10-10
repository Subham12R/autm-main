import SwiftUI

/// The robot head: a `size` × `size` box with the head at rest centred in it. Hops, the antenna's glow and the
/// floor shadow draw past the box without taking room in the layout. Without an explicit `look` it wears the
/// one saved in Settings. It follows the pointer in the friendly moods; `level` (0...1, the mic or its own
/// voice) drives the equaliser while listening and the mouth while speaking; bump `pokes` for a hop and a spin.
struct RobotHeadView: View {
    var look: RobotLook?
    let size: CGFloat
    var mood: RobotMood = .idle
    var paused = false
    var level: Double = 0
    var followsPointer = true
    var pokes = 0

    private var saved = SavedRobotLook()
    @State private var engine = Engine()
    @State private var anchor = ScreenAnchor()
    @Environment(\.displayScale) private var scale
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.settingsSnapshot) private var snapshot      // ImageRenderer can't draw the AppKit anchor

    init(look: RobotLook? = nil, size: CGFloat, mood: RobotMood = .idle, paused: Bool = false, level: Double = 0,
         followsPointer: Bool = true, pokes: Int = 0) {
        self.look = look
        self.size = size
        self.mood = mood
        self.paused = paused
        self.level = level
        self.followsPointer = followsPointer
        self.pokes = pokes
    }

    /// Below this the antenna's stem is dropped (the knob stays), so the head fills the room it took.
    static let antennaMinSize: CGFloat = 28

    var body: some View {
        let look = self.look ?? saved.value
        let shape = RobotShape.of(look.shape)
        let antenna = look.antenna && size >= Self.antennaMinSize
        let layout = RobotLayout(shape, antenna: antenna, box: size)
        let still = paused || reduceMotion || look.speed <= 0 || snapshot
        Color.clear
            .frame(width: size, height: size)
            .overlay(alignment: .topLeading) {
                TimelineView(.animation(minimumInterval: 1.0 / 30, paused: still)) { ctx in
                    let frame = engine.frame(at: ctx.date, still: still, mood: mood, level: level, pokes: pokes,
                                             pointer: followsPointer ? anchor.pointer(from: layout.headInBox) : nil,
                                             speed: look.speed, layout: layout, shape: shape, paint: look.paint,
                                             antenna: antenna, floorShadow: size >= 40, scale: scale)
                    if let frame {
                        Image(decorative: frame, scale: scale)
                            .resizable()
                            .frame(width: layout.canvas.width, height: layout.canvas.height)
                    }
                }
                .frame(width: layout.canvas.width, height: layout.canvas.height)
                .offset(x: -layout.padSide, y: -layout.padTop)
            }
            .background { if followsPointer && !snapshot { AnchorView(anchor: anchor) } }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }

    /// The head's life and its bitmap, kept across frames without touching @State.
    final class Engine {
        private let motion: RobotMotion
        private let renderer = RobotRenderer()
        private var last: Date?
        private var pokes = 0
        private var bitmap: CGContext?
        private var bitmapSize = (0, 0)

        init() {
            motion = RobotMotion(seed: Double.random(in: 0..<1), state: .idle)
        }

        func frame(at now: Date, still: Bool, mood: RobotMood, level: Double, pokes: Int, pointer: CGPoint?, speed: Double,
                   layout: RobotLayout, shape: RobotShape, paint: RobotPaint, antenna: Bool, floorShadow: Bool,
                   scale: CGFloat) -> CGImage? {
            motion.setState(mood)
            if pokes != self.pokes {
                if pokes > self.pokes { motion.poke() }
                self.pokes = pokes
            }
            if !still {
                let dt = min(0.1, max(0, now.timeIntervalSince(last ?? now)))
                motion.pointer = pointer.flatMap { hypot($0.x, $0.y) < 700 ? $0 : nil }
                motion.level = level
                motion.update(dt * speed)
            }
            last = still ? nil : now

            let w = Int((layout.canvas.width * scale).rounded(.up)), h = Int((layout.canvas.height * scale).rounded(.up))
            if bitmap == nil || bitmapSize != (w, h) {
                bitmap = RobotTextures.context(w, h)
                bitmap?.scaleBy(x: scale, y: scale)
                bitmapSize = (w, h)
            }
            guard let cg = bitmap else { return nil }
            cg.clear(CGRect(origin: .zero, size: layout.canvas))
            renderer.draw(cg, layout: layout, scale: scale, pose: still ? .still(mood) : motion.pose, motion: still ? nil : motion,
                          mood: mood, shape: shape, paint: paint, antenna: antenna, floorShadow: floorShadow)
            return cg.makeImage()
        }
    }
}
