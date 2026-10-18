# Recoil harness

Test and simulation harness for the engine-agnostic `RecoilController` (the C# reference for the
Unreal port in `../RecoilSystem`).

```
src/Recoil/            RecoilProfile, RecoilModifiers, RecoilController (unchanged)
src/Recoil.Harness/    fixed-timestep game loop, player aim models, scenarios, CSV/SVG output
tests/Recoil.Tests/    xUnit: controller behaviour + harness sanity checks
```

## Run

```
dotnet test
dotnet run --project src/Recoil.Harness -- list
dotnet run --project src/Recoil.Harness -- run all --fps 60 --out out
dotnet run --project src/Recoil.Harness -- fps spray
```

`run` prints a summary per scenario and writes `out/<scenario>.csv` (per-frame aim, player look,
recoil) and `out/<scenario>.svg` (spray through the crosshair + yaw/pitch over time).
`fps` runs one scenario at 30/60/144/240/1000 fps and reports how far the final aim drifts.

Each frame the loop fires due shots (`OnShot`), asks the aimer for the player's look delta,
then adds `look + Tick(dt, look)` to the camera. Bullets go where the crosshair was when fired.

## Move a tuned profile into Unreal

```
dotnet run --project src/Recoil.Harness -- export rifle --py out/rifle_recoil.py
```

This prints every runtime field of the profile in Unreal's copy/paste text format. You can
paste each value into the `RecoilProfile` data asset's Details panel (right-click the
property > Paste), or select the asset(s) in the Content Browser and run the generated
script with *Tools > Execute Python Script*. The script needs the *Python Editor Script
Plugin*. Save the asset afterwards.

Copy the pattern itself, not the `Gen*` settings: the C# and Unreal generators use
different RNGs, so the same seed gives a different pattern. For the same reason, don't
press *Generate Pattern* on the asset after pasting.

## Weapons

`src/Recoil.Harness/Weapons.cs` holds the weapon design table: horizontal pull (X) and
vertical kick (Y) per shot in table units, a fire rate and a feel note. `--scale` converts
units to degrees (default 0.08, which puts the R4-C's 7.0 at 0.56 deg/shot). Each gun gets a
30-entry pattern (looping from shot 20). The vertical kick climbs over the first 10 shots,
and the horizontal is the table's pull plus a centred random wobble. The wobble only
shapes the spray, so the table's X sets the direction. Some rows carry overrides taken from
their feel note, such as the VSN's late left drift or the R4-C swinging right after shot 12.
The fire rates are approximate.

```
dotnet run --project src/Recoil.Harness -- weapons                 # compare every gun
dotnet run --project src/Recoil.Harness -- run all --weapon r4-c   # traces for one gun
dotnet run --project src/Recoil.Harness -- export r4-c --py out/r4c.py
```

Aimers: `NoAimer` (hands off) and `CompensatingAimer` (pulls toward the target with a gain
and a reaction delay). Add scenarios in `Scenarios.cs`.
