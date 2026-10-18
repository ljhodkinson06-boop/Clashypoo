using System;
using System.Collections.Generic;
using System.Numerics;

namespace RecoilHarness;

/// When the trigger is held. Times are seconds from the start of the run.
public readonly record struct TriggerWindow(float Start, float End);

/// The player's own mouse/stick input. Returns the look delta (degrees) for this frame.
public interface IAimer
{
    Vector2 Look(float time, float dt, Vector2 aim);
}

/// Hands off the mouse.
public sealed class NoAimer : IAimer
{
    public Vector2 Look(float time, float dt, Vector2 aim) => Vector2.Zero;
}

/// Pulls the crosshair back toward the target, reacting to where the aim was
/// <see cref="ReactionDelay"/> seconds ago. Gain is the correction rate (1/s).
public sealed class CompensatingAimer : IAimer
{
    public float Gain = 12f;
    public float ReactionDelay = 0.08f;
    readonly List<(float Time, Vector2 Aim)> _history = new();

    public Vector2 Look(float time, float dt, Vector2 aim)
    {
        _history.Add((time, aim));
        Vector2 seen = _history[0].Aim;
        for (int i = _history.Count - 1; i >= 0; i--)
        {
            if (_history[i].Time <= time - ReactionDelay) { seen = _history[i].Aim; break; }
        }
        // Don't chase further than the crosshair actually is off target.
        Vector2 step = -seen * (1f - MathF.Exp(-Gain * dt));
        return new Vector2(Clamp(step.X, aim.X), Clamp(step.Y, aim.Y));
    }

    static float Clamp(float step, float current) =>
        current >= 0 ? Math.Clamp(step, -current, 0) : Math.Clamp(step, 0, -current);
}

public sealed class SimConfig
{
    public string Name = "run";
    public RecoilProfile Profile;
    public RecoilModifiers Modifiers = RecoilModifiers.None;
    public float Rpm = 600f;
    public List<TriggerWindow> Trigger = new();
    public float Duration = 3f;
    public float Fps = 60f;
    public int Seed = 1;
    public Func<IAimer> Aimer = () => new NoAimer();
}

public readonly record struct Frame(float Time, Vector2 Aim, Vector2 Look, Vector2 Recoil, bool Firing, int ShotsFired);

public readonly record struct Shot(int Index, float Time, Vector2 Aim);

public sealed class SimResult
{
    public SimConfig Config;
    public List<Frame> Frames = new();
    public List<Shot> Shots = new();

    public Vector2 FinalAim => Frames.Count == 0 ? Vector2.Zero : Frames[^1].Aim;

    public float PeakAim
    {
        get { float m = 0; foreach (var f in Frames) m = MathF.Max(m, f.Aim.Length()); return m; }
    }

    /// Mean distance of where each bullet went from the target (degrees).
    public float MeanShotError
    {
        get
        {
            if (Shots.Count == 0) return 0;
            float sum = 0; foreach (var s in Shots) sum += s.Aim.Length();
            return sum / Shots.Count;
        }
    }

    /// Seconds from the last shot until the aim stops moving (< 0.05 deg/s). NaN if never.
    public float SettleTime
    {
        get
        {
            if (Shots.Count == 0) return float.NaN;
            float last = Shots[^1].Time;
            float fps = Config.Fps;
            for (int i = Frames.Count - 1; i >= 0; i--)
            {
                var f = Frames[i];
                if (f.Time <= last) break;
                if ((f.Recoil + f.Look).Length() * fps > 0.05f)
                    return i == Frames.Count - 1 ? float.NaN : Frames[i + 1].Time - last;
            }
            return 0;
        }
    }
}

/// Fixed-timestep game loop: fire -> read player input -> tick recoil -> move camera.
public static class Simulator
{
    public static SimResult Run(SimConfig cfg)
    {
        var controller = new RecoilController(cfg.Profile, cfg.Seed);
        var aimer = cfg.Aimer();
        var result = new SimResult { Config = cfg };

        float dt = 1f / cfg.Fps;
        float interval = 60f / cfg.Rpm;
        float nextShot = 0f;
        bool wasFiring = false;
        Vector2 aim = Vector2.Zero;
        int frames = (int)MathF.Ceiling(cfg.Duration * cfg.Fps);

        for (int n = 0; n < frames; n++)
        {
            float t = n * dt;
            bool firing = IsHeld(cfg.Trigger, t);

            if (firing)
            {
                if (!wasFiring) nextShot = MathF.Max(nextShot, t);
                // Several shots per frame are possible at low frame rates.
                while (nextShot <= t + 1e-6f)
                {
                    result.Shots.Add(new Shot(result.Shots.Count, t, aim));
                    controller.OnShot(cfg.Modifiers);
                    nextShot += interval;
                }
            }
            wasFiring = firing;

            Vector2 look = aimer.Look(t, dt, aim);
            Vector2 recoil = controller.Tick(dt, look);
            aim += look + recoil;

            result.Frames.Add(new Frame(t + dt, aim, look, recoil, firing, result.Shots.Count));
        }
        return result;
    }

    static bool IsHeld(List<TriggerWindow> windows, float t)
    {
        foreach (var w in windows) if (t >= w.Start && t < w.End) return true;
        return false;
    }
}
