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
        "spray" => "30-round spray at 600 RPM, hands off",
        "spray-comp" => "30-round spray, player pulls down (gain 12/s, 80 ms reaction)",
        "spray-ads" => "30-round spray with ADS modifiers (V 0.7, H 0.6, spread 0.5)",
        "long-spray" => "50-round spray, runs past the pattern into the loop",
        "burst-reset" => "5 x 3-round bursts, 350 ms gaps (pattern restarts each burst)",
        "burst-chain" => "5 x 3-round bursts, 150 ms gaps (pattern carries on)",
        _ => null,
    };

    public static SimConfig Build(string name, float fps = 60f, int seed = 1)
    {
        var cfg = new SimConfig { Name = name, Profile = Rifle(), Fps = fps, Seed = seed };
        switch (name)
        {
            case "tap":
                cfg.Trigger.Add(new(0f, 0.01f));
                cfg.Duration = 1.5f;
                break;
            case "spray":
                cfg.Trigger.Add(new(0f, 2.999f));
                cfg.Duration = 4.5f;
                break;
            case "spray-comp":
                cfg.Trigger.Add(new(0f, 2.999f));
                cfg.Duration = 4.5f;
                cfg.Aimer = () => new CompensatingAimer();
                break;
            case "spray-ads":
                cfg.Trigger.Add(new(0f, 2.999f));
                cfg.Duration = 4.5f;
                cfg.Modifiers = new RecoilModifiers { Vertical = 0.7f, Horizontal = 0.6f, Spread = 0.5f };
                break;
            case "long-spray":
                cfg.Trigger.Add(new(0f, 4.999f));
                cfg.Duration = 6.5f;
                break;
            case "burst-reset":
                Bursts(cfg.Trigger, count: 5, gap: 0.35f);
                cfg.Duration = 3.5f;
                break;
            case "burst-chain":
                Bursts(cfg.Trigger, count: 5, gap: 0.15f);
                cfg.Duration = 3.5f;
                break;
            default:
                return null;
        }
        return cfg;
    }

    /// 3 shots at 600 RPM per burst; gap is measured from the last shot of one burst
    /// to the first shot of the next.
    static void Bursts(List<TriggerWindow> trigger, int count, float gap)
    {
        float t = 0f;
        for (int i = 0; i < count; i++)
        {
            trigger.Add(new(t, t + 0.25f));
            t += 0.2f + gap;
        }
    }
}
