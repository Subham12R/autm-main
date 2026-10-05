import SwiftUI

enum Theme {
    static let expandedSize = CGSize(width: 420, height: 120)   // notch clearance + one icon row
    static let confirmSize  = CGSize(width: 440, height: 160)   // prompt + detail + Approve / Deny
    static let iconTile: CGFloat = 52                           // glass app-icon tile in the expanded row
    static let hubSize      = CGSize(width: 640, height: 280)   // widgets: header + one widget + tab bar
    static let panelSize    = CGSize(width: 680, height: 320)   // fixed; only SwiftUI content animates
    static let wing: CGFloat = 56                               // visible black beside the notch, each side
    static let fallbackNotch = CGSize(width: 160, height: 32)   // fake notch on screens without one
    static let hoverTolerance: CGFloat = 6

    static let collapsedRadii: (top: CGFloat, bottom: CGFloat) = (6, 12)
    static let expandedRadii:  (top: CGFloat, bottom: CGFloat) = (18, 28)
    static let hubRadii:       (top: CGFloat, bottom: CGFloat) = (18, 32)

    static let notchBlack  = Color.black
    static let textPrimary = Color.white
    static let textMuted   = Color.white.opacity(0.55)
    static let granted     = Color(red: 0.36, green: 0.86, blue: 0.52)

    // liquid: opening overshoots a touch and settles; closing tucks away with no bounce
    static let open     = Animation.spring(duration: 0.5, bounce: 0.24)
    static let close    = Animation.spring(duration: 0.34, bounce: 0)
    /// What's inside the open notch: in just after the shape starts growing, out before it shrinks.
    static let contentIn  = Animation.easeOut(duration: 0.26).delay(0.08)
    static let contentOut = Animation.easeIn(duration: 0.1)
    static let textSwap = Animation.easeInOut(duration: 0.2)
    static let reveal   = Animation.spring(response: 0.6, dampingFraction: 0.8)   // first appearance

    /// How long the notch peeks open for each lifecycle event (seconds).
    enum Peek {
        static let start: TimeInterval     = 2.5
        static let appChange: TimeInterval = 1.5
        static let done: TimeInterval      = 1.8
        static let failed: TimeInterval    = 3.0
        static let grace: TimeInterval     = 0.5   // after collapse, before clearing the task
    }
}
