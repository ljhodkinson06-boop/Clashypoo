using System;
using System.Collections.Generic;
using System.Linq;
using System.Numerics;

namespace RecoilHarness;

/// One gun from the design table. X/Y are in table units (not degrees): X = horizontal
/// pull per shot (+right), Y = vertical kick per shot. <see cref="Weapons.DefaultScale"/>
/// turns them into degrees. The shaping fields are also in table units.
public sealed record WeaponSpec(string Name, float X, float Y, float Rpm, string Feel)
{
    public float Growth { get; init; } = 0.6f;               // extra climb over the first 10 shots (0.6 = +60%)
    public float Wobble { get; init; } = 1.5f;               // random horizontal walk around the pull
    public Vector2 Spread { get; init; } = new(1.5f, 0.5f);  // per-shot random jitter (+/-)
    public float FirstShot { get; init; } = 1f;              // FirstShotMultiplier
    public int PullFrom { get; init; } = 0;                  // horizontal pull starts at this shot
    public int LateFrom { get; init; } = -1;                 // from this shot on, pull is LateX instead
    public float LateX { get; init; }

    public const int Shots = 30;
    public const int LoopFrom = 20;

    /// Command-line name: "VECTOR .45" -> "vector-45", "9x19 VSN" -> "9x19-vsn".
    public string Slug => string.Join("-", Name.ToLowerInvariant().Replace(".", "")
                                               .Split(' ', StringSplitOptions.RemoveEmptyEntries));

    /// Stable across runs and machines (string.GetHashCode is randomised per process).
    public int Seed
    {
        get
        {
            uint h = 2166136261;
            foreach (char c in Slug) { h ^= c; h *= 16777619; }
            return (int)(h & 0x7fffffff);
        }
    }

    public float PullAt(int shot) =>
        shot < PullFrom ? 0f : LateFrom >= 0 && shot >= LateFrom ? LateX : X;

    public RecoilProfile ToProfile(float scale = Weapons.DefaultScale)
    {
        var pattern = RecoilProfile.Generate(Shots, Y * scale, Wobble * scale, Growth, Seed);
        // Centre the random walk so it only shapes the spray: the table's pull alone decides
        // which way it goes over a magazine (otherwise a "left" gun can wander right).
        float wander = pattern.Average(v => v.X);
        for (int i = 0; i < pattern.Count; i++)
            pattern[i] = pattern[i] with { X = pattern[i].X - wander + PullAt(i) * scale };
        return new RecoilProfile
        {
            Pattern = pattern,
            LoopFrom = LoopFrom,
            RandomSpread = Spread * scale,
            FirstShotMultiplier = FirstShot,
        };
    }
}

public static class Weapons
{
    /// Degrees per table unit. 0.08 puts the R4-C (Y 7.0) at 0.56 deg/shot, the same climb as
    /// the harness's default rifle. Change it with --scale to make every gun harder or easier.
    public const float DefaultScale = 0.08f;

    // X/Y and the feel notes are the design table. RPM is approximate, for simulation only.
    // The shaping overrides are an interpretation of the feel notes; tune them freely.
    public static readonly IReadOnlyList<WeaponSpec> All = new WeaponSpec[]
    {
        new("MPX",        0.0f,  1.8f,  830, "Almost pure vertical"),
        new("MP5K",       0.0f,  2.2f,  800, "Low vertical jump"),
        new("UMP45",     -0.1f,  2.5f,  600, "Very minimal"),
        new("9MM C1",     0.0f,  3.5f,  575, "Linear vertical") { Growth = 0f },
        new("T5 SMG",    -0.1f,  3.45f, 900, "Slight left lean"),
        new("SMG-11",    -0.1f,  4.0f, 1270, "Fast vertical climb") { Growth = 1.0f },
        new("V308",       0.0f,  4.1f,  700, "Straight vertical") { Wobble = 0.75f },
        new("552 COMM",  -0.3f,  4.5f,  690, "Slight left drift"),
        new("ARX200",    -0.5f,  4.5f,  700, "Moderate left lean"),
        new("T95 LMG",   -0.1f,  4.5f,  650, "Low vertical bias"),
        new("SMG-12",     0.8f,  5.0f, 1100, "Heavy right drift / RNG bounce") { Wobble = 4f, Spread = new(4f, 1f) },
        new("C8-SFW",    -0.2f,  5.7f,  837, "Strong vertical jump") { FirstShot = 1.3f },
        new("9x19 VSN",  -0.5f,  6.4f,  750, "Left drift after 5 shots") { PullFrom = 5 },
        new("AK-12",     -0.7f,  7.0f,  850, "Heavy left slant"),
        new("C7E",       -0.6f,  7.0f,  800, "Strong vertical, left pull"),
        new("R4-C",      -0.6f,  7.0f,  860, "High kick, drifts right later") { LateFrom = 12, LateX = 0.3f },
        new("416-C",     -0.7f,  7.0f,  740, "Strong initial vertical & left sway") { FirstShot = 1.3f },
        new("MK17",       2.0f,  7.0f,  585, "Intense right slant"),
        new("556XI",      2.4f,  8.0f,  690, "Strong right slant"),
        new("MP5",       -0.8f,  8.1f,  800, "Vertical with high left jump") { Spread = new(2.5f, 0.5f) },
        new("VECTOR .45", 0.0f,  8.9f, 1200, "Extreme fast vertical acceleration") { Growth = 1.2f },
        new("F2",        -0.3f, 10.0f,  980, "Massive vertical kick"),
        new("MP7",        1.0f, 15.5f, 1080, "Sharp right drift, immense vertical"),
    };

    public static WeaponSpec Find(string slug) =>
        All.FirstOrDefault(w => string.Equals(w.Slug, slug, StringComparison.OrdinalIgnoreCase));
}
