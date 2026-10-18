using System.Collections.Generic;
using System.Linq;
using System.Numerics;
using System.Text;

namespace RecoilHarness;

/// Writes a RecoilProfile in the forms the Unreal editor accepts for URecoilProfile.
/// Only the runtime fields are exported: the Gen* fields are left alone because the C#
/// and Unreal generators use different RNGs, so the same seed gives a different pattern.
public static class UnrealExport
{
    /// Property name -> text the Details panel accepts via right-click > Paste.
    public static List<(string Property, string Value)> Properties(RecoilProfile p) => new()
    {
        ("Pattern", "(" + string.Join(",", p.Pattern.Select(V2)) + ")"),
        ("LoopFrom", p.LoopFrom.ToString()),
        ("RandomSpread", V2(p.RandomSpread)),
        ("FirstShotMultiplier", F(p.FirstShotMultiplier)),
        ("KickSpeed", F(p.KickSpeed)),
        ("RecoveryDelay", F(p.RecoveryDelay)),
        ("RecoverySpeed", F(p.RecoverySpeed)),
        ("RecoveryFraction", F(p.RecoveryFraction)),
        ("PatternResetTime", F(p.PatternResetTime)),
    };

    public static string DetailsText(RecoilProfile p)
    {
        var sb = new StringBuilder();
        foreach (var (prop, value) in Properties(p)) sb.Append(prop).Append('\n').Append(value).Append("\n\n");
        return sb.ToString();
    }

    /// Editor Python that writes every runtime field onto the RecoilProfile assets selected
    /// in the Content Browser. Needs the Python Editor Script Plugin enabled.
    public static string Python(RecoilProfile p, string name)
    {
        var sb = new StringBuilder();
        sb.Append($"# Recoil profile '{name}' exported from RecoilHarness.\n");
        sb.Append("# Select RecoilProfile asset(s) in the Content Browser, then run this via\n");
        sb.Append("# Tools > Execute Python Script (or paste it into the Output Log's Python console).\n");
        sb.Append("import unreal\n\n");
        sb.Append("pattern = [\n");
        foreach (var v in p.Pattern) sb.Append($"    unreal.Vector2D({F(v.X)}, {F(v.Y)}),\n");
        sb.Append("]\n\n");
        sb.Append("values = {\n");
        sb.Append("    'pattern': pattern,\n");
        sb.Append($"    'loop_from': {p.LoopFrom},\n");
        sb.Append($"    'random_spread': unreal.Vector2D({F(p.RandomSpread.X)}, {F(p.RandomSpread.Y)}),\n");
        sb.Append($"    'first_shot_multiplier': {F(p.FirstShotMultiplier)},\n");
        sb.Append($"    'kick_speed': {F(p.KickSpeed)},\n");
        sb.Append($"    'recovery_delay': {F(p.RecoveryDelay)},\n");
        sb.Append($"    'recovery_speed': {F(p.RecoverySpeed)},\n");
        sb.Append($"    'recovery_fraction': {F(p.RecoveryFraction)},\n");
        sb.Append($"    'pattern_reset_time': {F(p.PatternResetTime)},\n");
        sb.Append("}\n\n");
        sb.Append("assets = [a for a in unreal.EditorUtilityLibrary.get_selected_assets()\n");
        sb.Append("          if isinstance(a, unreal.RecoilProfile)]\n");
        sb.Append("if not assets:\n");
        sb.Append("    unreal.log_warning('Select at least one RecoilProfile asset first.')\n");
        sb.Append("for asset in assets:\n");
        sb.Append("    for key, value in values.items():\n");
        sb.Append("        asset.set_editor_property(key, value)\n");
        sb.Append($"    unreal.log(f'Applied recoil profile {name} to {{asset.get_path_name()}}: save the asset to keep it.')\n");
        return sb.ToString();
    }

    static string F(float v) => v.ToString("F6");
    static string V2(Vector2 v) => $"(X={F(v.X)},Y={F(v.Y)})";
}
