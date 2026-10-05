#include <metal_stdlib>
#include <SwiftUI/SwiftUI_Metal.h>
using namespace metal;

// The agent: a living orb, Grok-voice style. A sphere of slow luminous "nebula" (domain-warped noise
// wrapped on the sphere), a bright core, a fresnel rim, a soft specular that leans toward the pointer,
// and a bloom around it. Used as a SwiftUI colorEffect; returns premultiplied color.
//
//   energy      0 still ... 1 lively (speed, core brightness, bloom)
//   turbulence  how much the inside churns
//   spin        0..1: a bright arc sweeping around the rim (thinking)
//   radius      the sphere's radius as a fraction of the half-frame (breath / pops scale it)
//   look        where the highlight leans, -1...1 (pointer)

static float o_hash(float3 p) {
    p = fract(p * 0.3183099 + 0.1);
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

static float o_noise(float3 x) {
    float3 i = floor(x);
    float3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(o_hash(i + float3(0, 0, 0)), o_hash(i + float3(1, 0, 0)), f.x),
                   mix(o_hash(i + float3(0, 1, 0)), o_hash(i + float3(1, 1, 0)), f.x), f.y),
               mix(mix(o_hash(i + float3(0, 0, 1)), o_hash(i + float3(1, 0, 1)), f.x),
                   mix(o_hash(i + float3(0, 1, 1)), o_hash(i + float3(1, 1, 1)), f.x), f.y), f.z);
}

static float o_fbm(float3 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 4; i++) {
        v += a * o_noise(p);
        p = p * 2.02 + float3(1.7, 9.2, 3.1);
        a *= 0.5;
    }
    return v;
}

static float3 o_rotY(float3 p, float a) {
    float c = cos(a), s = sin(a);
    return float3(c * p.x + s * p.z, p.y, -s * p.x + c * p.z);
}

[[ stitchable ]] half4 agentOrb(float2 position, half4 color, float2 size, float time,
                                float energy, float turbulence, float spin, float radius, float2 look,
                                half4 core, half4 rim, half4 deep, float glow) {
    float side = min(size.x, size.y);
    float2 p = (position - size * 0.5) / (side * 0.5);          // -1...1, y down
    float R = max(radius, 0.05);
    float r = length(p) / R;
    float aa = 2.5 / (side * 0.5 * R);                            // ~1 px in sphere units

    float3 cCore = float3(core.rgb), cRim = float3(rim.rgb), cDeep = float3(deep.rgb);
    float t = time * (0.18 + 0.55 * energy);

    // bloom outside (and under) the sphere
    float halo = exp(-max(r - 1.0, 0.0) * (5.5 - 2.0 * energy)) * (0.22 + 0.45 * energy) * glow;
    halo *= 1.0 - smoothstep(0.7, 0.98, length(p));                // gone before the frame's edge
    float3 outCol = mix(cRim, cCore, 0.25) * halo;
    float outA = halo * 0.9;

    if (r >= 1.0 + aa) {
        return half4(half3(outCol), half(outA));
    }

    // the sphere: a point on its front surface, turned slowly so the nebula drifts across
    float2 q = p / R;
    float z = sqrt(max(0.0, 1.0 - min(dot(q, q), 1.0)));
    float3 n = float3(q.x, -q.y, z);
    float3 s = o_rotY(n, t * 0.6);

    // domain warp: churn grows with turbulence and energy
    float k = 1.6 + 1.2 * turbulence;
    float3 w = float3(o_fbm(s * k + float3(0, t, 0)), o_fbm(s * k + float3(5.2, -t, 1.3)), 0);
    float nb = o_fbm(s * (k * 1.4) + 2.4 * w * (0.6 + turbulence) + float3(0, 0, t * 0.7));
    float swirl = smoothstep(0.32, 0.82, nb);

    // inside: deep toward the edge, rim color in the clouds, a hot core in the middle
    float centre = pow(z, 1.6);
    float3 col = mix(cDeep, cRim, swirl * (0.55 + 0.45 * centre));
    float coreAmt = pow(centre, 3.0) * (0.35 + 0.65 * energy) + swirl * centre * 0.35;
    col = mix(col, cCore, clamp(coreAmt, 0.0, 1.0));

    // fresnel rim and the thinking arc
    float fres = pow(1.0 - z, 2.4);
    col += cRim * fres * (0.55 + 0.6 * energy) * glow;
    if (spin > 0.001) {
        float ang = atan2(q.y, q.x);
        float sweep = time * 4.2;
        float d = abs(fmod(ang - sweep + 31.4159265, 6.2831853) - 3.14159265);
        col += cCore * exp(-d * d * 6.0) * smoothstep(0.55, 1.0, sqrt(dot(q, q))) * spin * 1.1;
    }

    // specular, leaning toward the pointer
    float2 hl = float2(-0.36, -0.42) + look * float2(0.22, 0.16);
    float spec = exp(-dot(q - hl, q - hl) * 9.0);
    col += float3(1.0) * spec * 0.38;

    col *= (0.55 + 0.45 * glow);
    float a = 1.0 - smoothstep(1.0 - aa, 1.0 + aa, r);
    float3 outC = col * a + outCol * (1.0 - a);
    float outAlpha = a + outA * (1.0 - a);
    return half4(half3(outC), half(outAlpha));
}
