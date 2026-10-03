#include <metal_stdlib>
#include <SwiftUI/SwiftUI_Metal.h>
using namespace metal;

// Flowing "aurora" gradient: domain-warped fractal noise mapped onto a cool palette,
// rising from the bottom edge. Used as a SwiftUI colorEffect (returns premultiplied color).

static float hash(float2 p) {
    p = fract(p * float2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

static float noise(float2 p) {
    float2 i = floor(p);
    float2 f = fract(p);
    float2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + float2(1, 0)), u.x),
               mix(hash(i + float2(0, 1)), hash(i + float2(1, 1)), u.x), u.y);
}

static float fbm(float2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) {
        v += a * noise(p);
        p = p * 2.03 + float2(1.7, 9.2);
        a *= 0.5;
    }
    return v;
}

[[ stitchable ]] half4 auroraGradient(float2 position, half4 color, float2 size, float time, float intensity) {
    float2 uv = position / size;                         // 0..1, y grows downward
    float2 p = uv * float2(size.x / size.y, 1.0) * 1.4;
    float t = time * 0.07;

    // two rounds of domain warping give the slow, ink-in-water flow
    float2 q = float2(fbm(p + float2(0.0, t)), fbm(p + float2(5.2, 1.3) - t));
    float2 r = float2(fbm(p + 3.0 * q + float2(1.7, 9.2) + 1.3 * t),
                      fbm(p + 3.0 * q + float2(8.3, 2.8) - t));
    float n = fbm(p + 2.5 * r);

    float3 indigo = float3(0.20, 0.18, 0.70);
    float3 violet = float3(0.50, 0.32, 1.00);
    float3 blue   = float3(0.18, 0.52, 1.00);
    float3 teal   = float3(0.10, 0.78, 0.82);

    float3 col = mix(indigo, violet, smoothstep(0.25, 0.75, n));
    col = mix(col, blue, smoothstep(0.35, 0.95, length(q)) * 0.8);
    col = mix(col, teal, smoothstep(0.55, 1.0, r.x) * 0.55);

    // strongest at the bottom, gone by about the middle; softer toward the sides
    float rise = smoothstep(0.30, 1.0, uv.y);
    float sides = 0.55 + 0.45 * smoothstep(0.0, 0.3, uv.x) * smoothstep(1.0, 0.7, uv.x);
    float a = clamp(rise * sides * (0.45 + 0.75 * n) * intensity, 0.0, 1.0);

    return half4(half3(col * a), half(a));
}
