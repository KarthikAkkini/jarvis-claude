#version 440
// Jarvis's core: a sphere of flowing plasma with a bright rim, turning HUD rings and a ring that ripples with sound.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix; float qt_Opacity;
    float time; float level; float energy; float open;
    vec4 c1; vec4 c2; vec4 c3;
};
const float PI = 3.14159265;
float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
float fbm(vec2 p) { float a = 0.5, s = 0.0; for (int i = 0; i < 4; i++) { s += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p; a *= 0.5; } return s; }
float ring(float r, float at, float w) { return exp(-pow((r - at) / w, 2.0)); }
float arcs(float a, float n, float fill) { float x = fract(a / (2.0 * PI) * n); return smoothstep(0.0, 0.02, x) * smoothstep(fill, fill - 0.02, x); }
void main() {
    vec2 p = (qt_TexCoord0 - 0.5) * 2.0;
    float r = length(p) / max(open, 0.001), a = atan(p.y, p.x), t = time;
    float R = 0.40 + 0.035 * level + 0.008 * sin(t * 1.7);
    vec3 col = vec3(0.0); float alpha = 0.0;
    if (r < R) {                                            // the sphere: noise wrapped round it, brightest in the veins
        float z = sqrt(max(0.0, 1.0 - (r * r) / (R * R)));
        vec2 q = p / max(open, 0.001) / R / (0.55 + z) * 1.7;
        float sp = t * (0.18 + 0.5 * energy);
        vec2 w = vec2(fbm(q + vec2(sp, 0.0)), fbm(q + vec2(5.2, -sp)));
        float f = fbm(q * 1.6 + 2.4 * w + vec2(0.0, sp * 0.6));
        float vein = pow(1.0 - abs(2.0 * f - 1.0), 5.0);
        float rim = pow(1.0 - z, 2.4);
        col += mix(c2.rgb, c3.rgb, smoothstep(0.3, 0.7, w.x)) * (0.20 + 0.5 * f);
        col += mix(c1.rgb, vec3(1.0), 0.45) * vein * (0.8 + 1.4 * level + 0.6 * energy);
        col += c1.rgb * rim * 1.5;
        col += vec3(1.0) * exp(-r * r * 60.0) * (0.25 + 0.7 * level);
        alpha = 0.86;
    }
    float wave = 0.018 * sin(a * 9.0 + t * 3.1) + 0.014 * sin(a * 14.0 - t * 4.3) + 0.010 * sin(a * 23.0 + t * 6.7);
    vec3 g = vec3(0.0);
    g += c1.rgb * exp(-max(r - R, 0.0) * 9.0) * step(R, r) * (0.55 + 0.7 * level);                         // glow
    g += mix(c1.rgb, vec3(1.0), 0.3) * ring(r, R + 0.055 + wave * (0.25 + 5.0 * level), 0.0045) * 1.2;     // voice ring
    g += c3.rgb * ring(r, R + 0.055 - wave * (0.25 + 4.0 * level), 0.004) * 0.7;
    g += c1.rgb * ring(r, 0.60, 0.0035) * arcs(a + t * 0.25, 3.0, 0.72) * 0.9;                             // HUD rings
    g += c2.rgb * ring(r, 0.655, 0.013) * arcs(a - t * 0.42, 5.0, 0.30) * 0.85;
    g += c1.rgb * ring(r, 0.72, 0.010) * step(0.72, fract(a / (2.0 * PI) * 120.0 + t * 0.2)) * 0.55;       // ticks
    g += c3.rgb * ring(r, 0.79, 0.003) * arcs(a + t * (0.6 + 2.0 * energy), 2.0, 0.22) * 1.3;
    g += c1.rgb * ring(r, 0.86, 0.002) * 0.25;
    float n = 46.0, sec = floor((a + PI + t * 0.06) / (2.0 * PI) * n), h = hash(vec2(sec, 3.0));           // sparks drifting out
    float rr = mix(0.46, 0.97, fract(h * 7.0 + t * (0.03 + 0.07 * h) * (1.0 + 2.0 * energy)));
    float aa = (sec + 0.5) / n * 2.0 * PI - PI - t * 0.06;
    vec2 d = p / max(open, 0.001) - rr * vec2(cos(aa), sin(aa));
    g += mix(c1.rgb, vec3(1.0), h) * exp(-dot(d, d) * 26000.0) * smoothstep(0.97, 0.7, rr) * 1.4;
    g *= smoothstep(1.0, 0.86, r);
    col += g; alpha = max(alpha * smoothstep(R, R - 0.01, r), clamp(max(g.r, max(g.g, g.b)), 0.0, 1.0));
    col = min(col, vec3(1.0)); alpha = max(alpha, max(col.r, max(col.g, col.b)) * 0.9);
    fragColor = vec4(min(col, vec3(alpha)), alpha) * qt_Opacity;
}
