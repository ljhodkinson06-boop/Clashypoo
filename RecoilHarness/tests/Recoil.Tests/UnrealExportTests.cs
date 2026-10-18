using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Numerics;
using System.Text.RegularExpressions;
using Xunit;

namespace RecoilHarness.Tests;

public class UnrealExportTests
{
    static RecoilProfile Sample() => new()
    {
        Pattern = new() { new(0.1f, 0.55f), new(-0.25f, 0.6f), new(0f, 0.7f) },
        LoopFrom = 1,
        RandomSpread = new(0.12f, 0.04f),
        FirstShotMultiplier = 1.5f,
        KickSpeed = 32f,
    };

    static Dictionary<string, string> Props(RecoilProfile p) =>
        UnrealExport.Properties(p).ToDictionary(x => x.Property, x => x.Value);

    [Fact]
    public void Pattern_UsesUnrealArrayOfVector2DText()
    {
        Assert.Equal("((X=0.100000,Y=0.550000),(X=-0.250000,Y=0.600000),(X=0.000000,Y=0.700000))",
                     Props(Sample())["Pattern"]);
    }

    [Fact]
    public void Pattern_RoundTripsThroughText()
    {
        var p = Scenarios.Rifle();
        var parsed = Regex.Matches(Props(p)["Pattern"], @"\(X=([-\d.]+),Y=([-\d.]+)\)")
            .Select(m => new Vector2(float.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture),
                                     float.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture)))
            .ToList();
        Assert.Equal(p.Pattern.Count, parsed.Count);
        for (int i = 0; i < parsed.Count; i++)
            Assert.True((parsed[i] - p.Pattern[i]).Length() < 1e-5f, $"shot {i}");
    }

    [Fact]
    public void ScalarsAndStructs_UseUnrealText()
    {
        var props = Props(Sample());
        Assert.Equal("1", props["LoopFrom"]);
        Assert.Equal("(X=0.120000,Y=0.040000)", props["RandomSpread"]);
        Assert.Equal("1.500000", props["FirstShotMultiplier"]);
        Assert.Equal("32.000000", props["KickSpeed"]);
    }

    [Fact]
    public void ExportsEveryRuntimeFieldOfTheUnrealAsset()
    {
        // Must match the runtime UPROPERTYs in RecoilSystem/.../RecoilProfile.h (not the Gen* ones).
        var expected = new[] { "Pattern", "LoopFrom", "RandomSpread", "FirstShotMultiplier", "KickSpeed",
                               "RecoveryDelay", "RecoverySpeed", "RecoveryFraction", "PatternResetTime" };
        Assert.Equal(expected, UnrealExport.Properties(Sample()).Select(x => x.Property));
    }

    [Fact]
    public void Python_SetsEveryFieldOnSelectedRecoilProfiles()
    {
        string py = UnrealExport.Python(Sample(), "test");
        foreach (var key in new[] { "pattern", "loop_from", "random_spread", "first_shot_multiplier", "kick_speed",
                                    "recovery_delay", "recovery_speed", "recovery_fraction", "pattern_reset_time" })
            Assert.Contains($"'{key}':", py);
        Assert.Contains("unreal.Vector2D(-0.250000, 0.600000)", py);
        Assert.Contains("isinstance(a, unreal.RecoilProfile)", py);
        Assert.Contains("{asset.get_path_name()}", py);
    }
}
