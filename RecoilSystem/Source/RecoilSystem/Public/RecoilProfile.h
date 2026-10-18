#pragma once

#include "CoreMinimal.h"
#include "Engine/DataAsset.h"
#include "RecoilProfile.generated.h"

/**
 * Per-weapon recoil data. Units are degrees; X = yaw (+right), Y = pitch (+up).
 * Create one per gun: Content Browser > Miscellaneous > Data Asset > RecoilProfile.
 */
UCLASS(BlueprintType)
class RECOILSYSTEM_API URecoilProfile : public UPrimaryDataAsset
{
	GENERATED_BODY()

public:
	/** Kick for shot 0, 1, 2, ... Fill by hand or press Generate Pattern. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Pattern")
	TArray<FVector2D> Pattern;

	/** After the last entry, the pattern repeats from this index. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Pattern", meta = (ClampMin = "0"))
	int32 LoopFrom = 0;

	/** +/- random jitter added to every shot on top of the pattern. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Pattern")
	FVector2D RandomSpread = FVector2D(0.12, 0.04);

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Pattern", meta = (ClampMin = "0"))
	float FirstShotMultiplier = 1.f;

	/** How fast the camera reaches each kick (1/s). Lower feels floatier. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Feel", meta = (ClampMin = "0.1"))
	float KickSpeed = 30.f;

	/** Seconds after the last shot before recovery starts. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Feel", meta = (ClampMin = "0"))
	float RecoveryDelay = 0.1f;

	/** Recovery rate (1/s). */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Feel", meta = (ClampMin = "0"))
	float RecoverySpeed = 8.f;

	/** Share of uncompensated recoil that recovers after a burst. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Feel", meta = (ClampMin = "0", ClampMax = "1"))
	float RecoveryFraction = 0.5f;

	/** Pause after which the pattern restarts at shot 0. */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Feel", meta = (ClampMin = "0"))
	float PatternResetTime = 0.25f;

	UPROPERTY(EditAnywhere, Category = "Generator", meta = (ClampMin = "1"))
	int32 GenShots = 30;

	UPROPERTY(EditAnywhere, Category = "Generator")
	float GenVertical = 0.55f;

	UPROPERTY(EditAnywhere, Category = "Generator")
	float GenHorizontal = 0.35f;

	/** How much harder the climb gets over the first 10 shots (0.6 = +60%). */
	UPROPERTY(EditAnywhere, Category = "Generator")
	float GenVerticalGrowth = 0.6f;

	/** Same seed = same learnable pattern every match. */
	UPROPERTY(EditAnywhere, Category = "Generator")
	int32 GenSeed = 4201;

	/** Overwrites Pattern from the Generator settings. */
	UFUNCTION(CallInEditor, Category = "Generator")
	void GeneratePattern();

	FVector2D SamplePattern(int32 ShotIndex) const;
};
