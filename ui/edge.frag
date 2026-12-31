#version 440
// Light flowing along the edges of the whole screen, brighter with sound; and a wave that opens from the middle on waking.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix; float qt_Opacity;
    float time; float level; float wave; float veil; float aspect;
    vec4 c1; vec4 c2; vec4 c3;
};
void main() {
    vec2 u = qt_TexCoord0, p = (u - 0.5) * vec2(aspect, 1.0);
    float d = min(min(u.x, 1.0 - u.x) * aspect, min(u.y, 1.0 - u.y));
    float a = atan(p.y, p.x);
    float flow = 0.5 + 0.28 * sin(a * 2.0 + time * 0.9) + 0.22 * sin(a * 5.0 - time * 1.4);
    float w = 0.010 + 0.022 * flow + 0.045 * level;
    float glow = exp(-d / w) * (0.30 + 0.45 * flow + 0.6 * level);
    vec3 c = mix(mix(c1.rgb, c2.rgb, 0.5 + 0.5 * sin(a + time * 0.5)), c3.rgb, 0.5 + 0.5 * sin(a * 2.0 - time * 0.7));
    vec3 g = c * glow + mix(c1.rgb, vec3(1.0), 0.6) * exp(-d / 0.0025) * (0.35 + 0.5 * flow);
    float r = length(p);                                    // the opening shock wave
    g += mix(c1.rgb, vec3(1.0), 0.35) * exp(-pow((r - wave * 1.25) / 0.035, 2.0)) * (1.0 - wave) * step(0.001, wave) * 1.1;
    float grid = 0.0;                                       // a faint hex-like dot grid, lit from the middle
    vec2 q = p * 34.0; q.x += 0.5 * mod(floor(q.y), 2.0); vec2 f = fract(q) - 0.5;
    grid = exp(-dot(f, f) * 160.0) * exp(-abs(r - 0.25 - 0.55 * fract(time * 0.12)) * 7.0) * veil;
    g += c1.rgb * grid * 0.55;
    float dark = veil * (0.66 + 0.20 * smoothstep(0.2, 0.9, r));
    g = min(g, vec3(1.0)); float al = max(dark, max(g.r, max(g.g, g.b)));
    vec3 base = vec3(0.006, 0.016, 0.04) * dark;
    fragColor = vec4(min(base + g, vec3(al)), al) * qt_Opacity;
}
