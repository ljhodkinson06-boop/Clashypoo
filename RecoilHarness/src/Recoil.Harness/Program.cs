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
          recoil list                          list scenarios
          recoil run <scenario|all> [options]  run and write CSV + SVG traces
          recoil fps [scenario]                compare a scenario across frame rates (default: spray)

        options:
          --fps <n>     frame rate (default 60)
          --seed <n>    jitter seed (default 1)
          --out <dir>   output directory (default ./out)
        """;

    public static int Main(string[] args)
    {
        if (args.Length == 0) args = new[] { "run", "all" };
        var opts = ParseOptions(args.Skip(1).ToArray(), out var positional);

        switch (args[0])
        {
            case "list":
                foreach (var n in Scenarios.Names) Console.WriteLine($"  {n,-12} {Scenarios.Describe(n)}");
                return 0;

            case "run":
            {
                string which = positional.FirstOrDefault() ?? "all";
                var names = which == "all" ? Scenarios.Names : new[] { which };
                if (names.Any(n => Scenarios.Describe(n) == null)) return Fail($"unknown scenario '{which}'");

                string outDir = opts.GetValueOrDefault("out", "out");
                Directory.CreateDirectory(outDir);
                float fps = float.Parse(opts.GetValueOrDefault("fps", "60"));
                int seed = int.Parse(opts.GetValueOrDefault("seed", "1"));

                PrintHeader();
                foreach (var n in names)
                {
                    var r = Simulator.Run(Scenarios.Build(n, fps, seed));
                    PrintRow(n, r);
                    Output.WriteCsv(r, Path.Combine(outDir, $"{n}.csv"));
                    Output.WriteSvg(r, Path.Combine(outDir, $"{n}.svg"));
                }
                Console.WriteLine($"\ntraces written to {Path.GetFullPath(outDir)}");
                return 0;
            }

            case "fps":
            {
                string n = positional.FirstOrDefault() ?? "spray";
                if (Scenarios.Describe(n) == null) return Fail($"unknown scenario '{n}'");
                int seed = int.Parse(opts.GetValueOrDefault("seed", "1"));

                var baseline = Simulator.Run(Scenarios.Build(n, 1000f, seed));
                PrintHeader("fps");
                float worst = 0;
                foreach (float fps in new[] { 30f, 60f, 144f, 240f, 1000f })
                {
                    var r = Simulator.Run(Scenarios.Build(n, fps, seed));
                    PrintRow($"{fps:0}", r);
                    worst = MathF.Max(worst, (r.FinalAim - baseline.FinalAim).Length());
                }
                Console.WriteLine($"\nworst final-aim drift vs 1000 fps: {worst:F5} deg");
                return 0;
            }

            case "-h": case "--help": case "help":
                Console.WriteLine(Usage);
                return 0;

            default:
                return Fail($"unknown command '{args[0]}'");
        }
    }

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
