#pragma once

#include "CoreMinimal.h"
#include "RecoilTypes.generated.h"

/** Multipliers from attachments, stance and ADS. 1 = unchanged, 0.8 = 20% less. */
USTRUCT(BlueprintType)
struct RECOILSYSTEM_API FRecoilModifiers
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Recoil", meta = (ClampMin = "0"))
	float Vertical = 1.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Recoil", meta = (ClampMin = "0"))
	float Horizontal = 1.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Recoil", meta = (ClampMin = "0"))
	float Spread = 1.f;

	FRecoilModifiers operator*(const FRecoilModifiers& Other) const
	{
		FRecoilModifiers Result;
		Result.Vertical = Vertical * Other.Vertical;
		Result.Horizontal = Horizontal * Other.Horizontal;
		Result.Spread = Spread * Other.Spread;
		return Result;
	}
};
