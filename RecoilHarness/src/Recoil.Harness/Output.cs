using System;
using System.IO;
using System.Linq;
using System.Numerics;
using System.Text;

namespace RecoilHarness;

public static class Output
{
    public static void WriteCsv(SimResult r, string path)
    {
        var sb = new StringBuilder("time,aim_x,aim_y,look_x,look_y,recoil_x,recoil_y,firing,shots\n");
        foreach (var f in r.Frames)
            sb.Append($"{f.Time:F5},{f.Aim.X:F5},{f.Aim.Y:F5},{f.Look.X:F5},{f.Look.Y:F5}," +
                      $"{f.Recoil.X:F5},{f.Recoil.Y:F5},{(f.Firing ? 1 : 0)},{f.ShotsFired}\n");
        File.WriteAllText(path, sb.ToString());
    }

    /// Two panels: the spray as seen through the crosshair (left) and yaw/pitch over time (right).
    public static void WriteSvg(SimResult r, string path)
    {
        const int W = 900, H = 420, Pad = 40, PanelW = 400;
        var sb = new StringBuilder();
        sb.Append($"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' font-family='sans-serif' font-size='11'>");
        sb.Append($"<rect width='{W}' height='{H}' fill='#fff'/>");
        sb.Append($"<text x='{Pad}' y='22' font-size='14' font-weight='bold'>{r.Config.Name} @ {r.Config.Fps:0} fps</text>");

        // --- Spray panel ---
        float maxX = MathF.Max(0.5f, r.Frames.Max(f => MathF.Abs(f.Aim.X)));
        float maxY = MathF.Max(0.5f, r.Frames.Max(f => MathF.Abs(f.Aim.Y)));
        float scale = (PanelW - 2 * Pad) / (2 * MathF.Max(maxX, maxY) * 1.1f);
        float cx = PanelW / 2f, cy = H / 2f + 10;
        string P(Vector2 a) => $"{cx + a.X * scale:F1},{cy - a.Y * scale:F1}";

        sb.Append($"<line x1='{Pad}' y1='{cy}' x2='{PanelW - Pad}' y2='{cy}' stroke='#ccc'/>");
        sb.Append($"<line x1='{cx}' y1='{Pad}' x2='{cx}' y2='{H - Pad + 20}' stroke='#ccc'/>");
        sb.Append($"<polyline fill='none' stroke='#4a7bd0' stroke-width='1.2' points='{P(Vector2.Zero)} {string.Join(" ", r.Frames.Select(f => P(f.Aim)))}'/>");
        foreach (var s in r.Shots)
        {
            sb.Append($"<circle cx='{cx + s.Aim.X * scale:F1}' cy='{cy - s.Aim.Y * scale:F1}' r='3' fill='#d0543c' fill-opacity='0.8'/>");
            if (s.Index % 5 == 0)
                sb.Append($"<text x='{cx + s.Aim.X * scale + 5:F1}' y='{cy - s.Aim.Y * scale + 4:F1}' fill='#555'>{s.Index}</text>");
        }
        sb.Append($"<text x='{Pad}' y='{H - 8}' fill='#555'>red = bullet aim, blue = crosshair path. " +
                  $"1 deg = {scale:F0}px</text>");

        // --- Time panel ---
        float x0 = PanelW + Pad, x1 = W - Pad, y0 = Pad, y1 = H - Pad;
        float tMax = r.Config.Duration;
        float vMax = MathF.Max(maxX, maxY) * 1.1f;
        string T(float t, float v) => $"{x0 + t / tMax * (x1 - x0):F1},{(y0 + y1) / 2 - v / vMax * (y1 - y0) / 2:F1}";

        sb.Append($"<line x1='{x0}' y1='{(y0 + y1) / 2}' x2='{x1}' y2='{(y0 + y1) / 2}' stroke='#ccc'/>");
        sb.Append($"<line x1='{x0}' y1='{y0}' x2='{x0}' y2='{y1}' stroke='#ccc'/>");
        foreach (var w in r.Config.Trigger)
        {
            float a = x0 + w.Start / tMax * (x1 - x0), b = x0 + MathF.Min(w.End, tMax) / tMax * (x1 - x0);
            sb.Append($"<rect x='{a:F1}' y='{y0}' width='{MathF.Max(1, b - a):F1}' height='{y1 - y0}' fill='#f3e3c3' fill-opacity='0.6'/>");
        }
        sb.Append($"<polyline fill='none' stroke='#2e8b57' stroke-width='1.4' points='{string.Join(" ", r.Frames.Select(f => T(f.Time, f.Aim.Y)))}'/>");
        sb.Append($"<polyline fill='none' stroke='#8a4fc2' stroke-width='1.4' points='{string.Join(" ", r.Frames.Select(f => T(f.Time, f.Aim.X)))}'/>");
        sb.Append($"<text x='{x0}' y='{y1 + 16}' fill='#555'>green = pitch, purple = yaw, shaded = trigger held. " +
                  $"0-{tMax:0.#} s, +/-{vMax:F1} deg</text>");

        sb.Append("</svg>");
        File.WriteAllText(path, sb.ToString());
    }
}
