using System;
using Xunit;

namespace RecoilHarness.Tests;

/// Sanity checks on the harness itself, so scenario numbers can be trusted.
public class SimulatorTests
{
    [Theory]
    [InlineData(30f)]
    [InlineData(60f)]
    [InlineData(144f)]
    [InlineData(240f)]
    public void Spray_FiresThirtyShotsAtAnyFrameRate(float fps)
    {
        var r = Simulator.Run(Scenarios.Build("spray", fps));
        Assert.Equal(30, r.Shots.Count);
    }

    [Theory]
    [InlineData("burst-reset")]
    [InlineData("burst-chain")]
    public void Bursts_FireThreeShotsEach(string name)
    {
        Assert.Equal(15, Simulator.Run(Scenarios.Build(name)).Shots.Count);
    }

    [Fact]
    public void Tap_FiresOnce()
    {
        Assert.Single(Simulator.Run(Scenarios.Build("tap")).Shots);
    }

    [Fact]
    public void FirstShot_GoesWhereTheCrosshairStarted()
    {
        var r = Simulator.Run(Scenarios.Build("spray"));
        Assert.Equal(System.Numerics.Vector2.Zero, r.Shots[0].Aim);
    }

    [Fact]
    public void Compensating_BeatsHandsOff()
    {
        var off = Simulator.Run(Scenarios.Build("spray"));
        var comp = Simulator.Run(Scenarios.Build("spray-comp"));
        Assert.True(comp.MeanShotError < off.MeanShotError * 0.6f,
            $"compensated {comp.MeanShotError:F3} vs hands-off {off.MeanShotError:F3}");
    }

    [Fact]
    public void Ads_ReducesPeakClimb()
    {
        var hip = Simulator.Run(Scenarios.Build("spray"));
        var ads = Simulator.Run(Scenarios.Build("spray-ads"));
        Assert.True(ads.PeakAim < hip.PeakAim * 0.8f);
    }

    [Fact]
    public void BurstsWithResets_ClimbLessThanChainedBursts()
    {
        var reset = Simulator.Run(Scenarios.Build("burst-reset"));
        var chain = Simulator.Run(Scenarios.Build("burst-chain"));
        Assert.True(reset.MeanShotError < chain.MeanShotError);
    }

    [Fact]
    public void Spray_SettlesAfterTriggerRelease()
    {
        var r = Simulator.Run(Scenarios.Build("spray"));
        Assert.False(float.IsNaN(r.SettleTime));
        Assert.InRange(r.SettleTime, 0.1f, 1.5f);
    }

    [Theory]
    [InlineData("tap")]
    [InlineData("spray")]
    [InlineData("burst-reset")]
    public void FinalAim_IsFrameRateIndependent(string name)
    {
        var slow = Simulator.Run(Scenarios.Build(name, 30f));
        var fast = Simulator.Run(Scenarios.Build(name, 1000f));
        Assert.True((slow.FinalAim - fast.FinalAim).Length() < 0.01f,
            $"30 fps {slow.FinalAim} vs 1000 fps {fast.FinalAim}");
    }

    [Fact]
    public void UnknownScenario_ReturnsNull()
    {
        Assert.Null(Scenarios.Build("nope"));
    }
}
