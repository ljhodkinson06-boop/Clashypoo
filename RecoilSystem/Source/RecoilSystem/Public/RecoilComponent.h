#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "RecoilTypes.h"
#include "RecoilComponent.generated.h"

class AController;
class URecoilProfile;

DECLARE_DYNAMIC_MULTICAST_DELEGATE_TwoParams(FOnRecoilShot, FVector2D, Kick, int32, ShotIndex);

/**
 * Applies weapon recoil to the owning pawn's control rotation.
 * Add it to your character (or to a weapon actor owned by the character)
 * and call OnShot once per bullet on the owning client.
 */
UCLASS(ClassGroup = (Combat), meta = (BlueprintSpawnableComponent))
class RECOILSYSTEM_API URecoilComponent : public UActorComponent
{
	GENERATED_BODY()

public:
	URecoilComponent();

	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Recoil")
	TObjectPtr<URecoilProfile> Profile;

	/** Base seed for per-shot jitter. Jitter is deterministic per (seed, burst, shot). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Recoil")
	int32 Seed = 0;

	/** Prints shot index and recoil state on screen while playtesting. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Recoil")
	bool bDrawDebug = false;

	/** Fires on every shot with the aim kick. Hook weapon mesh kick and camera shake here. */
	UPROPERTY(BlueprintAssignable, Category = "Recoil")
	FOnRecoilShot OnRecoilShot;

	UFUNCTION(BlueprintCallable, Category = "Recoil")
	void SetProfile(URecoilProfile* NewProfile);

	UFUNCTION(BlueprintCallable, Category = "Recoil")
	void ResetRecoil();

	/** Call once per bullet fired, on the owning client. */
	UFUNCTION(BlueprintCallable, Category = "Recoil")
	void OnShot(const FRecoilModifiers& Modifiers);

	UFUNCTION(BlueprintPure, Category = "Recoil")
	int32 GetShotIndex() const { return ShotIndex; }

	UFUNCTION(BlueprintPure, Category = "Recoil", meta = (DisplayName = "Combine Recoil Modifiers", CompactNodeTitle = "*"))
	static FRecoilModifiers CombineModifiers(const FRecoilModifiers& A, const FRecoilModifiers& B);

	virtual void TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction) override;

protected:
	virtual void BeginPlay() override;

private:
	AController* GetLocalController() const;
	static double Consume(double Owed, double Input);

	int32 ShotIndex = 0;
	int32 BurstCount = 0;
	float TimeSinceShot = 1e9f;
	FVector2D Pending = FVector2D::ZeroVector;     // kick not yet applied to the camera
	FVector2D Recoverable = FVector2D::ZeroVector; // applied kick that recovery may still return
	FRotator LastAppliedRotation = FRotator::ZeroRotator;
	bool bHasLastRotation = false;
};
