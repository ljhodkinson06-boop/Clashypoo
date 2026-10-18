using System;
using System.Collections.Generic;
using System.Numerics;

/// Per-weapon recoil data. Units are degrees; X = yaw (+right), Y = pitch (+up).
public sealed class RecoilProfile
{
    public List<Vector2> Pattern = new();     // kick for shot 0, 1, 2, ...
    public int LoopFrom = 0;                  // after the last entry, repeat from here
    public Vector2 RandomSpread = new(0.12f, 0.04f); // +/- jitter added per shot
    public float FirstShotMultiplier = 1.0f;

    public float KickSpeed = 30f;             // how fast the camera reaches the kick (1/s)
    public float RecoveryDelay = 0.10f;       // seconds after last shot before recovery starts
    public float RecoverySpeed = 8f;          // recovery rate (1/s)
    public float RecoveryFraction = 0.5f;     // share of uncompensated recoil that recovers
    public float PatternResetTime = 0.25f;    // pause after which the pattern restarts at shot 0

    /// Deterministic generator: same seed = same learnable pattern every match.
    public static List<Vector2> Generate(int shots, float vertical, float horizontal,
                                         float verticalGrowth, int seed)
    {
        var rng = new Random(seed);
        var list = new List<Vector2>(shots);
        float drift = 0f;
        for (int i = 0; i < shots; i++)
        {
            drift = Math.Clamp(drift + ((float)rng.NextDouble() * 2f - 1f) * horizontal * 0.6f,
                               -horizontal, horizontal);
            float v = vertical * (1f + verticalGrowth * MathF.Min(i, 10) / 10f);
            list.Add(new Vector2(drift, v));
        }
        return list;
    }
}

/// Multipliers from attachments / stance / ADS. 1 = unchanged, 0.8 = 20% less.
public struct RecoilModifiers
{
    public float Vertical, Horizontal, Spread;
    public static RecoilModifiers None => new() { Vertical = 1, Horizontal = 1, Spread = 1 };

    public static RecoilModifiers operator *(RecoilModifiers a, RecoilModifiers b) => new()
    {
        Vertical = a.Vertical * b.Vertical,
        Horizontal = a.Horizontal * b.Horizontal,
        Spread = a.Spread * b.Spread,
    };
}

/// Engine-agnostic recoil state machine. One instance per player/weapon holder.
public sealed class RecoilController
{
    readonly Random _rng;
    RecoilProfile _profile;
    int _shotIndex;
    float _timeSinceShot = float.MaxValue;
    Vector2 _pending;      // kick not yet applied to the camera
    Vector2 _recoverable;  // applied kick that recovery may still return

    public RecoilController(RecoilProfile profile, int seed = 0)
    {
        _rng = new Random(seed);
        SetProfile(profile);
    }

    public void SetProfile(RecoilProfile profile)
    {
        _profile = profile;
        Reset();
    }

    public void Reset()
    {
        _shotIndex = 0;
        _timeSinceShot = float.MaxValue;
        _pending = Vector2.Zero;
        _recoverable = Vector2.Zero;
    }

    /// Call once per bullet fired.
    public void OnShot(RecoilModifiers mods)
    {
        if (_timeSinceShot > _profile.PatternResetTime) _shotIndex = 0;

        Vector2 kick = SamplePattern(_shotIndex);
        if (_shotIndex == 0) kick *= _profile.FirstShotMultiplier;

        kick += new Vector2(Jitter() * _profile.RandomSpread.X * mods.Spread,
                            Jitter() * _profile.RandomSpread.Y * mods.Spread);
        kick = new Vector2(kick.X * mods.Horizontal, kick.Y * mods.Vertical);

        _pending += kick;
        _shotIndex++;
        _timeSinceShot = 0f;
    }

    /// Call every frame. playerLook = the player's own aim input this frame, in degrees
    /// (same axes). Returns the extra rotation to add to the camera this frame.
    public Vector2 Tick(float dt, Vector2 playerLook)
    {
        _timeSinceShot += dt;

        // 1. Smoothly apply pending kick (frame-rate independent).
        float k = 1f - MathF.Exp(-_profile.KickSpeed * dt);
        Vector2 kickStep = _pending * k;
        _pending -= kickStep;
        _recoverable += kickStep * _profile.RecoveryFraction;

        // 2. Player pulling against recoil cancels what recovery would return.
        _recoverable = new Vector2(Consume(_recoverable.X, playerLook.X),
                                   Consume(_recoverable.Y, playerLook.Y));

        // 3. Recovery once firing has stopped and the kick has settled.
        Vector2 recoverStep = Vector2.Zero;
        if (_timeSinceShot > _profile.RecoveryDelay && _pending.LengthSquared() < 1e-6f)
        {
            float r = 1f - MathF.Exp(-_profile.RecoverySpeed * dt);
            recoverStep = _recoverable * r;
            _recoverable -= recoverStep;
        }

        return kickStep - recoverStep;
    }

    Vector2 SamplePattern(int i)
    {
        var p = _profile.Pattern;
        if (p.Count == 0) return Vector2.Zero;
        if (i < p.Count) return p[i];
        int start = Math.Clamp(_profile.LoopFrom, 0, p.Count - 1);
        return p[start + (i - p.Count) % (p.Count - start)];
    }

    float Jitter() => (float)_rng.NextDouble() * 2f - 1f;

    static float Consume(float owed, float input)
    {
        if (owed > 0 && input < 0) return MathF.Max(0, owed + input);
        if (owed < 0 && input > 0) return MathF.Min(0, owed + input);
        return owed;
    }
}
