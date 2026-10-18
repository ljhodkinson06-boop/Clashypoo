using System.Collections.Generic;

namespace RecoilHarness;

public static class Scenarios
{
    /// Matches the generator defaults in the Unreal port (RecoilSystem/URecoilProfile).
    public static RecoilProfile Rifle() => new()
    {
        Pattern = RecoilProfile.Generate(shots: 30, vertical: 0.55f, horizontal: 0.35f,
                                         verticalGrowth: 0.6f, seed: 4201),
        LoopFrom = 20,
    };

    public static readonly string[] Names =
        { "tap", "spray", "spray-comp", "spray-ads", "long-spray", "burst-reset", "burst-chain" };

    public static string Describe(string name) => name switch
    {
        "tap" => "single shot, hands off: kick then partial recovery",
        "spray" => "30-round spray, hands off",
        "spray-comp" => "30-round spray, player pulls down (gain 12/s, 80 ms reaction)",
        "spray-ads" => "30-round spray with ADS modifiers (V 0.7, H 0.6, spread 0.5)",
        "long-spray" => "50-round spray, runs past the pattern into the loop",
        "burst-reset" => "5 x 3-round bursts, 350 ms gaps (pattern restarts each burst)",
        "burst-chain" => "5 x 3-round bursts, 150 ms gaps (pattern carries on)",
        _ => null,
    };

    /// Settling time left after the last shot so recovery shows up in the trace.
    const float Tail = 2f;

    /// profile/rpm default to the harness rifle at 600 RPM.
    public static SimConfig Build(string name, float fps = 60f, int seed = 1,
                                  RecoilProfile profile = null, float rpm = 600f)
    {
        var cfg = new SimConfig { Name = name, Profile = profile ?? Rifle(), Rpm = rpm, Fps = fps, Seed = seed };
        float interval = 60f / rpm;
        switch (name)
        {
            case "tap":
                cfg.Trigger.Add(new(0f, 0.001f));
                cfg.Duration = 1.5f;
                break;
            case "spray":
                Spray(cfg, 30, interval);
                break;
            case "spray-comp":
                Spray(cfg, 30, interval);
                cfg.Aimer = () => new CompensatingAimer();
                break;
            case "spray-ads":
                Spray(cfg, 30, interval);
                cfg.Modifiers = new RecoilModifiers { Vertical = 0.7f, Horizontal = 0.6f, Spread = 0.5f };
                break;
            case "long-spray":
                Spray(cfg, 50, interval);
                break;
            case "burst-reset":
                Bursts(cfg, count: 5, gap: 0.35f, interval);
                break;
            case "burst-chain":
                Bursts(cfg, count: 5, gap: 0.15f, interval);
                break;
            default:
                return null;
        }
        return cfg;
    }

    /// Holds the trigger for exactly `shots` rounds.
    static void Spray(SimConfig cfg, int shots, float interval)
    {
        float end = shots * interval - 0.001f;
        cfg.Trigger.Add(new(0f, end));
        cfg.Duration = end + Tail;
    }

    /// 3-round bursts; gap is measured from the last shot of one burst to the first of the next.
    static void Bursts(SimConfig cfg, int count, float gap, float interval)
    {
        float t = 0f;
        for (int i = 0; i < count; i++)
        {
            cfg.Trigger.Add(new(t, t + 3 * interval - 0.001f));
            t += 2 * interval + gap;
        }
        cfg.Duration = t + Tail;
    }
}
