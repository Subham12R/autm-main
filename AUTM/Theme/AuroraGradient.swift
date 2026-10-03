import SwiftUI

/// GPU-animated flowing gradient (AuroraGradient.metal), the native take on a WebGL
/// shader background. Rises from the bottom edge and fades out toward the middle.
struct AuroraGradient: View {
    var intensity: Double = 0.9

    @State private var start = Date()

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30)) { ctx in
            let t = Float(ctx.date.timeIntervalSince(start))
            Rectangle()
                .fill(.black)
                .visualEffect { content, proxy in
                    content.colorEffect(ShaderLibrary.auroraGradient(.float2(proxy.size),
                                                                     .float(t),
                                                                     .float(Float(intensity))))
                }
        }
        .allowsHitTesting(false)
    }
}

#Preview {
    AuroraGradient()
        .frame(width: 560, height: 420)
        .background(.black)
}
