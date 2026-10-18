# Recoil System (UE5 plugin)

Siege-style weapon recoil: a learnable per-weapon spray pattern, small random jitter,
smooth kick, credit for the player's counter-pull, and partial recovery. It moves the
owning pawn's **control rotation**, so it works with any camera that follows it
(e.g. the First Person template's camera with *Use Pawn Control Rotation* ticked).

## Install

1. Your project must be a C++ project. If it's Blueprint-only, add any C++ class once
   via *Tools > New C++ Class* so it gets a `Source` folder.
2. Copy this `RecoilSystem` folder into `<YourProject>/Plugins/`.
3. Right-click your `.uproject` > *Generate Visual Studio project files*, then build
   (or just open the project and let it compile).
4. Check *Edit > Plugins > Gameplay > Recoil System* is enabled.

## Set up a weapon

1. Content Browser > *Miscellaneous > Data Asset* > **RecoilProfile**, e.g. `DA_Recoil_R4C`.
2. Tune the *Generator* values and press **Generate Pattern**, or type the pattern by hand.
   X = yaw (+right), Y = pitch (+up), in degrees per shot.
3. Add a **Recoil** component to your character and set its *Profile*
   (call *Set Profile* when the player swaps weapons).
4. In your fire logic, on the owning client, call **On Shot** once per bullet with the
   current modifiers. Combine modifiers with the *Combine Recoil Modifiers* (`*`) node:
   e.g. `VerticalGrip * ADS * Crouch`.
5. Bind **On Recoil Shot** to drive the cosmetic layer: weapon mesh kick, camera shake,
   muzzle flash. Keep that separate from the aim recoil.

Tick *Draw Debug* on the component to see shot index, pending kick, recoverable recoil
and the player's measured counter-pull on screen.

## Tuning order

`GenVertical` → `GenHorizontal` → `RecoveryFraction` → `KickSpeed` (25–40 feels right
for most rifles; lower is floatier). `PatternResetTime` controls how long the player
must stop firing before the spray starts again from shot 0.

## Multiplayer notes

- Recoil is only applied on the locally controlled pawn. UE replicates control rotation
  from the owning client, so the server sees the result through normal aim replication.
- Jitter is deterministic per `(Seed, burst, shot)`, so a server that tracks the same
  bursts can reproduce a client's kick for validation.
