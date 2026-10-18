using System;
using System.Collections.Generic;
using System.Linq;
using System.Numerics;
using Xunit;

namespace RecoilHarness.Tests;

public class RecoilControllerTests
{
    const float Dt = 1f / 240f;
    static readonly Vector2 NoLook = Vector2.Zero;

    /// No jitter, instant kick, nothing recovers: Tick right after OnShot returns the raw kick.
    static RecoilProfile Exact(params Vector2[] pattern) => new()
    {
        Pattern = pattern.ToList(),
        RandomSpread = Vector2.Zero,
        KickSpeed = 10_000f,
        RecoveryFraction = 0f,
    };

    static Vector2 Run(RecoilController c, float seconds, float dt = Dt, Vector2 look = default)
    {
        Vector2 total = Vector2.Zero;
        int frames = (int)MathF.Round(seconds / dt);
        for (int i = 0; i < frames; i++) total += c.Tick(dt, look);
        return total;
    }

    static Vector2 Kick(RecoilController c, RecoilModifiers? mods = null)
    {
        c.OnShot(mods ?? RecoilModifiers.None);
        return c.Tick(Dt, NoLook);
    }

    static void Near(float expected, float actual, float tol = 1e-3f) =>
        Assert.True(MathF.Abs(expected - actual) <= tol, $"expected {expected}, got {actual} (tol {tol})");

    static void Near(Vector2 expected, Vector2 actual, float tol = 1e-3f)
    {
        Near(expected.X, actual.X, tol);
        Near(expected.Y, actual.Y, tol);
    }

    // ---------------- Generator ----------------

    [Fact]
    public void Generate_SameSeed_SamePattern()
    {
        var a = RecoilProfile.Generate(30, 0.55f, 0.35f, 0.6f, 4201);
        var b = RecoilProfile.Generate(30, 0.55f, 0.35f, 0.6f, 4201);
        Assert.Equal(a, b);
    }

    [Fact]
    public void Generate_DifferentSeed_DifferentPattern()
    {
        var a = RecoilProfile.Generate(30, 0.55f, 0.35f, 0.6f, 1);
        var b = RecoilProfile.Generate(30, 0.55f, 0.35f, 0.6f, 2);
        Assert.NotEqual(a, b);
    }

    [Fact]
    public void Generate_HorizontalDriftStaysWithinBounds()
    {
        for (int seed = 0; seed < 200; seed++)
            foreach (var k in RecoilProfile.Generate(40, 0.5f, 0.3f, 0.6f, seed))
                Assert.InRange(k.X, -0.3f, 0.3f);
    }

    [Fact]
    public void Generate_VerticalGrowsOverFirstTenShotsThenFlattens()
    {
        var p = RecoilProfile.Generate(20, 0.5f, 0.3f, 0.6f, 9);
        Near(0.5f, p[0].Y, 1e-6f);
        Near(0.5f * 1.3f, p[5].Y, 1e-6f);
        Near(0.5f * 1.6f, p[10].Y, 1e-6f);
        Near(p[10].Y, p[19].Y, 1e-6f);
    }

    // ---------------- Pattern sampling ----------------

    [Fact]
    public void Pattern_IsAppliedInOrder()
    {
        var c = new RecoilController(Exact(new(0.1f, 1), new(-0.2f, 2), new(0.3f, 3)));
        Near(new Vector2(0.1f, 1), Kick(c));
        Near(new Vector2(-0.2f, 2), Kick(c));
        Near(new Vector2(0.3f, 3), Kick(c));
    }

    [Fact]
    public void Pattern_LoopsFromLoopFromAfterLastEntry()
    {
        var p = Exact(new(0, 1), new(0, 2), new(0, 3), new(0, 4));
        p.LoopFrom = 2;
        var c = new RecoilController(p);
        var ys = Enumerable.Range(0, 8).Select(_ => Kick(c).Y).ToArray();
        Assert.Equal(new[] { 1f, 2f, 3f, 4f, 3f, 4f, 3f, 4f }, ys.Select(y => MathF.Round(y)));
    }

    /// The Unreal port clamps LoopFrom into [0, Count-1]; the C# controller should agree
    /// rather than index out of range once the pattern runs out.
    [Theory]
    [InlineData(4, 4f)]   // == Count  -> UE repeats the last entry
    [InlineData(10, 4f)]  // >  Count  -> UE repeats the last entry
    [InlineData(-1, 1f)]  // negative  -> UE loops from the start
    public void Pattern_OutOfRangeLoopFrom_MatchesUnrealClamp(int loopFrom, float expectedFifth)
    {
        var p = Exact(new(0, 1), new(0, 2), new(0, 3), new(0, 4));
        p.LoopFrom = loopFrom;
        var c = new RecoilController(p);
        for (int i = 0; i < 4; i++) Kick(c);
        Near(expectedFifth, Kick(c).Y);
    }

    [Fact]
    public void Pattern_Empty_GivesNoKick()
    {
        var c = new RecoilController(Exact());
        for (int i = 0; i < 5; i++) Assert.Equal(Vector2.Zero, Kick(c));
    }

    [Fact]
    public void Pattern_RestartsAfterPauseLongerThanResetTime()
    {
        var c = new RecoilController(Exact(new(0, 1), new(0, 2), new(0, 3)));
        Kick(c);
        Run(c, 0.30f); // PatternResetTime = 0.25
        Near(1f, Kick(c).Y);
    }

    [Fact]
    public void Pattern_ContinuesAfterPauseShorterThanResetTime()
    {
        var c = new RecoilController(Exact(new(0, 1), new(0, 2), new(0, 3)));
        Kick(c);
        Run(c, 0.10f);
        Near(2f, Kick(c).Y);
    }

    [Fact]
    public void FirstShotMultiplier_AppliesOnlyToShotZero()
    {
        var p = Exact(new(0.5f, 1), new(0.5f, 1));
        p.FirstShotMultiplier = 2f;
        var c = new RecoilController(p);
        Near(new Vector2(1f, 2f), Kick(c));
        Near(new Vector2(0.5f, 1f), Kick(c));
    }

    // ---------------- Modifiers & jitter ----------------

    [Fact]
    public void Modifiers_ScaleEachAxis()
    {
        var c = new RecoilController(Exact(new Vector2(1, 1)));
        var mods = new RecoilModifiers { Vertical = 0.5f, Horizontal = 2f, Spread = 1f };
        Near(new Vector2(2f, 0.5f), Kick(c, mods));
    }

    [Fact]
    public void Modifiers_MultiplyComponentWise()
    {
        var a = new RecoilModifiers { Vertical = 0.8f, Horizontal = 0.5f, Spread = 2f };
        var b = new RecoilModifiers { Vertical = 0.5f, Horizontal = 0.5f, Spread = 0.25f };
        var m = a * b;
        Near(0.4f, m.Vertical, 1e-6f);
        Near(0.25f, m.Horizontal, 1e-6f);
        Near(0.5f, m.Spread, 1e-6f);
        var n = a * RecoilModifiers.None;
        Assert.Equal(a, n);
    }

    [Fact]
    public void Jitter_StaysWithinRandomSpread()
    {
        var p = Exact(Vector2.Zero);
        p.RandomSpread = new(0.12f, 0.04f);
        var c = new RecoilController(p, seed: 3);
        bool sawNonZero = false;
        for (int i = 0; i < 500; i++)
        {
            var k = Kick(c);
            Assert.InRange(k.X, -0.12f - 1e-5f, 0.12f + 1e-5f);
            Assert.InRange(k.Y, -0.04f - 1e-5f, 0.04f + 1e-5f);
            sawNonZero |= k != Vector2.Zero;
        }
        Assert.True(sawNonZero);
    }

    [Fact]
    public void Jitter_SpreadModifierZero_RemovesJitter()
    {
        var p = Exact(new Vector2(0.3f, 1));
        p.RandomSpread = new(0.5f, 0.5f);
        var c = new RecoilController(p, seed: 3);
        var mods = RecoilModifiers.None; mods.Spread = 0;
        Near(new Vector2(0.3f, 1), Kick(c, mods), 1e-6f);
    }

    [Fact]
    public void SameSeed_ProducesIdenticalOutput_DifferentSeedDoesNot()
    {
        List<Vector2> Trace(int seed)
        {
            var c = new RecoilController(new RecoilProfile { Pattern = RecoilProfile.Generate(10, 0.5f, 0.3f, 0.6f, 1) }, seed);
            var t = new List<Vector2>();
            for (int i = 0; i < 10; i++) { c.OnShot(RecoilModifiers.None); for (int f = 0; f < 6; f++) t.Add(c.Tick(1 / 60f, NoLook)); }
            return t;
        }
        Assert.Equal(Trace(5), Trace(5));
        Assert.NotEqual(Trace(5), Trace(6));
    }

    // ---------------- Kick smoothing & recovery ----------------

    static RecoilProfile Smooth(Vector2 kick) => new()
    {
        Pattern = new() { kick },
        RandomSpread = Vector2.Zero,
    };

    [Fact]
    public void SingleShot_HandsOff_ReachesFullKickThenRecoversFraction()
    {
        var c = new RecoilController(Smooth(new(0.4f, 1f)));
        c.OnShot(RecoilModifiers.None);
        Vector2 total = Vector2.Zero; float peak = 0;
        for (int i = 0; i < 3 * 240; i++) { total += c.Tick(Dt, NoLook); peak = MathF.Max(peak, total.Y); }
        Assert.True(peak > 0.99f, $"peak pitch {peak}");
        Near(new Vector2(0.2f, 0.5f), total); // RecoveryFraction = 0.5
    }

    [Fact]
    public void Recovery_DoesNotStartBeforeRecoveryDelay()
    {
        var p = Smooth(new(0, 1));
        p.KickSpeed = 10_000f;
        p.RecoveryDelay = 0.3f;
        var c = new RecoilController(p);
        c.OnShot(RecoilModifiers.None);
        Near(1f, Run(c, 0.29f).Y);
        Assert.True(Run(c, 0.2f).Y < -0.1f, "recovery should be underway after the delay");
    }

    [Fact]
    public void Kick_IsFrameRateIndependent()
    {
        // 0.1 s is a whole number of frames at both rates, so the exponential kick lines up exactly.
        Vector2 At(float dt, float seconds)
        {
            var c = new RecoilController(Smooth(new(0.4f, 1f)));
            c.OnShot(RecoilModifiers.None);
            return Run(c, seconds, dt);
        }
        Near(At(1 / 240f, 0.1f), At(1 / 30f, 0.1f), 1e-4f);
        Near(At(1 / 240f, 3f), At(1 / 30f, 3f), 1e-3f);
    }

    // ---------------- Player compensation ----------------

    /// Fires one instant kick of (0,1) then applies `pull` of player pitch spread over 0.1 s.
    /// Returns where the camera ends up (kick + recovery + player input).
    static float CameraAfterPull(float pull)
    {
        var p = Smooth(new(0, 1));
        p.KickSpeed = 10_000f;
        var c = new RecoilController(p);
        c.OnShot(RecoilModifiers.None);
        float camera = 0;
        for (int i = 0; i < 3 * 240; i++)
        {
            var look = i < 24 ? new Vector2(0, pull / 24f) : Vector2.Zero;
            camera += look.Y + c.Tick(Dt, look).Y;
        }
        return camera;
    }

    [Fact]
    public void PlayerPullingDownFully_CancelsRecovery_NoOvershoot()
    {
        Near(0f, CameraAfterPull(-1f)); // would be -0.5 if recovery still ran
    }

    [Fact]
    public void PlayerPullingDownPartly_RecoveryReturnsOnlyTheRest()
    {
        Near(0.5f, CameraAfterPull(-0.2f)); // 1 - 0.2 pulled - 0.3 recovered
    }

    [Fact]
    public void PlayerLookingWithRecoil_DoesNotConsumeRecovery()
    {
        Near(1f + 0.3f - 0.5f, CameraAfterPull(+0.3f));
    }

    // ---------------- Reset ----------------

    [Fact]
    public void Reset_DropsPendingKickAndPatternPosition()
    {
        var p = Smooth(new(0, 1));
        p.Pattern.Add(new(0, 5));
        var c = new RecoilController(p);
        c.OnShot(RecoilModifiers.None);
        c.Reset();
        Assert.Equal(Vector2.Zero, Run(c, 1f));
        c.OnShot(RecoilModifiers.None);
        Near(0.5f, Run(c, 3f).Y); // shot 0 again, half of it recovered
    }

    [Fact]
    public void SetProfile_ResetsState()
    {
        var c = new RecoilController(Smooth(new(0, 1)));
        c.OnShot(RecoilModifiers.None);
        c.SetProfile(Smooth(new(0, 2)));
        Assert.Equal(Vector2.Zero, Run(c, 1f));
    }
}
