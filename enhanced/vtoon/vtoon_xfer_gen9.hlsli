// Irradiance one lit neighbour received, from its own lit colour, albedo and pre-lighting luminance.
// Albedo must be divided out per pixel: averaging the lit colour of a 3x3 block and dividing by the centre
// pixel's albedo blew up on dark strand lines, and the 12 search directions smeared that into diagonal
// streaks across translucent bangs.
float3 XferIrradiance(float3 lit, float3 albedo, float preLum, float albedoFloor, out float gain) {
    gain = clamp(dot(lit, float3(0.2126, 0.7152, 0.0722)) / max(preLum, 0.025), 0.0, 8.0);
    return clamp((lit + albedoFloor * gain) / (albedo + albedoFloor), 0.0, 16.0);
}
