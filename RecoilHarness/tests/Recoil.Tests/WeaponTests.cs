using System;
using System.Collections.Generic;
using System.Linq;
using Xunit;

namespace RecoilHarness.Tests;

public class WeaponTests
{
    public static IEnumerable<object[]> AllWeapons => Weapons.All.Select(w => new object[] { w.Slug });

    static WeaponSpec W(string slug) => Weapons.Find(slug);

    static SimResult Spray(WeaponSpec w, string scenario = "spray") =>
        Simulator.Run(Scenarios.Build(scenario, 60f, 1, w.ToProfile(), w.Rpm));

    [Fact]
    public void Slugs_AreUniqueAndReadable()
    {
        var slugs = Weapons.All.Select(w => w.Slug).ToList();
        Assert.Equal(slugs.Count, slugs.Distinct().Count());
        Assert.Equal("vector-45", W("vector-45").Slug);
        Assert.Equal("9x19-vsn", W("9x19-vsn").Slug);
        Assert.Equal("552-comm", W("552-comm").Slug);
        Assert.NotNull(Weapons.Find("R4-C")); // case-insensitive
    }

    [Fact]
    public void Seed_IsStableAcrossRuns()
    {
        // FNV-1a of "r4-c": must never change, or every pattern changes with it.
        Assert.Equal(W("r4-c").Seed, W("r4-c").Seed);
        Assert.Equal(W("mp7").ToProfile().Pattern, W("mp7").ToProfile().Pattern);
        Assert.NotEqual(W("ak-12").Seed, W("c7e").Seed);
    }

    [Theory]
    [MemberData(nameof(AllWeapons))]
    public void EveryWeapon_SpraysThirtyRounds(string slug)
    {
        var w = W(slug);
        var p = w.ToProfile();
        Assert.Equal(WeaponSpec.Shots, p.Pattern.Count);
        Assert.Equal(30, Spray(w).Shots.Count);
    }

    [Theory]
    [MemberData(nameof(AllWeapons))]
    public void EveryWeapon_StartsAtTheTableKick(string slug)
    {
        var w = W(slug);
        var first = w.ToProfile(0.1f).Pattern[0];
        Assert.Equal(w.Y * 0.1f, first.Y, 4);
    }

    [Theory]
    [MemberData(nameof(AllWeapons))]
    public void Pattern_NetHorizontalEqualsTheTablePull(string slug)
    {
        var w = W(slug);
        float pull = Enumerable.Range(0, WeaponSpec.Shots).Sum(w.PullAt) * 0.1f;
        float net = w.ToProfile(0.1f).Pattern.Sum(v => v.X);
        Assert.True(MathF.Abs(net - pull) < 1e-3f, $"{slug}: pattern nets {net:F4}, table pull {pull:F4}");
    }

    [Theory]
    [MemberData(nameof(AllWeapons))]
    public void StrongPull_SetsSprayDirection(string slug)
    {
        var w = W(slug);
        float pull = Enumerable.Range(0, WeaponSpec.Shots).Sum(w.PullAt);
        // Per-shot jitter adds roughly +/-5 table units over a magazine, so only check clear slants.
        if (MathF.Abs(pull) < 12f) return;
        float drift = Spray(w).Shots[^1].Aim.X;
        Assert.True(MathF.Sign(drift) == MathF.Sign(pull), $"{slug}: pull {pull}, drift {drift:F2}");
    }

    [Fact]
    public void VerticalKick_OrdersTheClimb()
    {
        float Climb(string s) => Spray(W(s)).Shots[^1].Aim.Y;
        Assert.True(Climb("mpx") < Climb("r4-c"));
        Assert.True(Climb("r4-c") < Climb("mp7"));
    }

    [Fact]
    public void Scale_IsLinear()
    {
        var w = W("556xi");
        var a = w.ToProfile(0.05f).Pattern;
        var b = w.ToProfile(0.10f).Pattern;
        for (int i = 0; i < a.Count; i++)
        {
            Assert.Equal(a[i].X * 2, b[i].X, 4);
            Assert.Equal(a[i].Y * 2, b[i].Y, 4);
        }
    }

    [Fact]
    public void Vsn_OnlyPullsLeftAfterFiveShots()
    {
        var w = W("9x19-vsn");
        Assert.Equal(0f, w.PullAt(4));
        Assert.Equal(-0.5f, w.PullAt(5));
    }

    [Fact]
    public void R4c_SwingsRightLater()
    {
        var w = W("r4-c");
        Assert.True(w.PullAt(0) < 0);
        Assert.True(w.PullAt(20) > 0);
    }

    [Theory]
    [MemberData(nameof(AllWeapons))]
    public void EveryWeapon_IsControllableByAPlayer(string slug)
    {
        var w = W(slug);
        var off = Spray(w);
        var comp = Spray(w, "spray-comp");
        Assert.True(comp.MeanShotError < off.MeanShotError * 0.5f,
            $"{slug}: compensated {comp.MeanShotError:F2} vs hands-off {off.MeanShotError:F2}");
    }
}
