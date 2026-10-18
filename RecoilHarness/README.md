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

Aimers: `NoAimer` (hands off) and `CompensatingAimer` (pulls toward the target with a gain
and a reaction delay). Add scenarios in `Scenarios.cs`.
