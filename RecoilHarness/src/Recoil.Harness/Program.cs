using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace RecoilHarness;

public static class Program
{
    const string Usage = """
        Recoil harness - drives RecoilController through a fixed-timestep game loop.

        usage:
          recoil list                          list scenarios and weapons
          recoil weapons [--scale <x>]         spray every weapon and compare them
          recoil run <scenario|all> [options]  run and write CSV + SVG traces
          recoil fps [scenario] [options]      compare a scenario across frame rates (default: spray)
          recoil export [profile] [--py <file>] [--scale <x>]
                                               print a profile for the Unreal RecoilProfile asset
                                               (rifle or a weapon name; --py also writes an editor script)

        options:
          --weapon <name>  use a weapon's profile and fire rate (default: rifle at 600 RPM)
          --scale <x>      degrees per weapon-table unit (default 0.08)
          --fps <n>        frame rate (default 60)
          --seed <n>       jitter seed (default 1)
          --out <dir>      output directory (default ./out)
        """;

    public static int Main(string[] args)
    {
        if (args.Length == 0) args = new[] { "run", "all" };
        var opts = ParseOptions(args.Skip(1).ToArray(), out var positional);
        float scale = float.Parse(opts.GetValueOrDefault("scale", Weapons.DefaultScale.ToString()));
        int seed = int.Parse(opts.GetValueOrDefault("seed", "1"));

        switch (args[0])
        {
            case "list":
                Console.WriteLine("scenarios:");
                foreach (var n in Scenarios.Names) Console.WriteLine($"  {n,-12} {Scenarios.Describe(n)}");
                Console.WriteLine("\nweapons (--weapon <name>):");
                foreach (var w in Weapons.All) Console.WriteLine($"  {w.Slug,-12} {w.Rpm,5:0} RPM  {w.Feel}");
                return 0;

            case "weapons":
            {
                Console.WriteLine($"30-round sprays at 60 fps, scale {scale} deg/unit. climb/drift = where the last");
                Console.WriteLine("bullet went with hands off; comp err = mean miss with a player pulling down.\n");
                Console.WriteLine($"{"weapon",-12} {"rpm",5} {"kick/shot",10} {"pull/shot",10} {"climb",7} {"drift",7} {"comp err",9}  feel");
                Console.WriteLine(new string('-', 100));
                foreach (var w in Weapons.All)
                {
                    var off = Simulator.Run(Scenarios.Build("spray", 60f, seed, w.ToProfile(scale), w.Rpm));
                    var comp = Simulator.Run(Scenarios.Build("spray-comp", 60f, seed, w.ToProfile(scale), w.Rpm));
                    var last = off.Shots[^1].Aim;
                    Console.WriteLine($"{w.Slug,-12} {w.Rpm,5:0} {w.Y * scale,10:F3} {w.X * scale,10:F3} " +
                                      $"{last.Y,7:F2} {last.X,7:F2} {comp.MeanShotError,9:F3}  {w.Feel}");
                }
                Console.WriteLine("\n(angles in degrees)");
                return 0;
            }

            case "run":
            {
                string which = positional.FirstOrDefault() ?? "all";
                var names = which == "all" ? Scenarios.Names : new[] { which };
                if (names.Any(n => Scenarios.Describe(n) == null)) return Fail($"unknown scenario '{which}'");
                string weapon = opts.GetValueOrDefault("weapon", "rifle");
                if (!TryResolve(weapon, scale, out var profile, out float rpm)) return UnknownProfile(weapon);

                string outDir = opts.GetValueOrDefault("out", "out");
                Directory.CreateDirectory(outDir);
                float fps = float.Parse(opts.GetValueOrDefault("fps", "60"));
                string prefix = weapon == "rifle" ? "" : weapon + "_";

                Console.WriteLine($"{weapon} at {rpm:0} RPM");
                PrintHeader();
                foreach (var n in names)
                {
                    var cfg = Scenarios.Build(n, fps, seed, profile, rpm);
                    cfg.Name = prefix + n;
                    var r = Simulator.Run(cfg);
                    PrintRow(n, r);
                    Output.WriteCsv(r, Path.Combine(outDir, $"{prefix}{n}.csv"));
                    Output.WriteSvg(r, Path.Combine(outDir, $"{prefix}{n}.svg"));
                }
                Console.WriteLine($"\ntraces written to {Path.GetFullPath(outDir)}");
                return 0;
            }

            case "fps":
            {
                string n = positional.FirstOrDefault() ?? "spray";
                if (Scenarios.Describe(n) == null) return Fail($"unknown scenario '{n}'");
                string weapon = opts.GetValueOrDefault("weapon", "rifle");
                if (!TryResolve(weapon, scale, out var profile, out float rpm)) return UnknownProfile(weapon);

                var baseline = Simulator.Run(Scenarios.Build(n, 1000f, seed, profile, rpm));
                Console.WriteLine($"{weapon} at {rpm:0} RPM");
                PrintHeader("fps");
                float worst = 0;
                foreach (float fps in new[] { 30f, 60f, 144f, 240f, 1000f })
                {
                    var r = Simulator.Run(Scenarios.Build(n, fps, seed, profile, rpm));
                    PrintRow($"{fps:0}", r);
                    worst = MathF.Max(worst, (r.FinalAim - baseline.FinalAim).Length());
                }
                Console.WriteLine($"\nworst final-aim drift vs 1000 fps: {worst:F5} deg");
                return 0;
            }

            case "export":
            {
                string n = positional.FirstOrDefault() ?? "rifle";
                if (!TryResolve(n, scale, out var profile, out _)) return UnknownProfile(n);

                Console.WriteLine($"# Recoil profile '{n}' for URecoilProfile.");
                Console.WriteLine("# Details panel: right-click each property > Paste with the value below it.");
                Console.WriteLine("# Don't press Generate Pattern afterwards: it would overwrite Pattern.\n");
                Console.Write(UnrealExport.DetailsText(profile));

                if (opts.TryGetValue("py", out var pyPath))
                {
                    File.WriteAllText(pyPath, UnrealExport.Python(profile, n));
                    Console.WriteLine($"# Editor script written to {Path.GetFullPath(pyPath)}");
                    Console.WriteLine("# Select the asset(s), then Tools > Execute Python Script.");
                }
                return 0;
            }

            case "-h": case "--help": case "help":
                Console.WriteLine(Usage);
                return 0;

            default:
                return Fail($"unknown command '{args[0]}'");
        }
    }

    /// "rifle" is the harness default (600 RPM); anything else is a weapon from Weapons.All.
    static bool TryResolve(string name, float scale, out RecoilProfile profile, out float rpm)
    {
        rpm = 600f;
        profile = null;
        if (name == "rifle") { profile = Scenarios.Rifle(); return true; }
        var w = Weapons.Find(name);
        if (w == null) return false;
        profile = w.ToProfile(scale);
        rpm = w.Rpm;
        return true;
    }

    static int UnknownProfile(string name) =>
        Fail($"unknown weapon '{name}' (have: rifle, {string.Join(", ", Weapons.All.Select(w => w.Slug))})");

    static void PrintHeader(string first = "scenario")
    {
        Console.WriteLine("(angles in degrees, settle in seconds after the last shot)");
        Console.WriteLine($"{first,-12} {"shots",5} {"peak",7} {"meanErr",9} {"final yaw",11} {"final pitch",13} {"settle",9}");
        Console.WriteLine(new string('-', 72));
    }

    static void PrintRow(string label, SimResult r)
    {
        string settle = float.IsNaN(r.SettleTime) ? "never" : $"{r.SettleTime:F3}";
        Console.WriteLine($"{label,-12} {r.Shots.Count,5} {r.PeakAim,7:F3} {r.MeanShotError,9:F3} " +
                          $"{r.FinalAim.X,11:F4} {r.FinalAim.Y,13:F4} {settle,9}");
    }

    static Dictionary<string, string> ParseOptions(string[] args, out List<string> positional)
    {
        var opts = new Dictionary<string, string>();
        positional = new List<string>();
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i].StartsWith("--") && i + 1 < args.Length) opts[args[i][2..]] = args[++i];
            else positional.Add(args[i]);
        }
        return opts;
    }

    static int Fail(string msg)
    {
        Console.Error.WriteLine(msg);
        Console.Error.WriteLine(Usage);
        return 2;
    }
}
