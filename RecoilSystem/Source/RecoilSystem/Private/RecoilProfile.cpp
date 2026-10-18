#include "RecoilProfile.h"

void URecoilProfile::GeneratePattern()
{
	Modify();

	FRandomStream Stream(GenSeed);
	Pattern.Reset(GenShots);

	float Drift = 0.f;
	for (int32 i = 0; i < GenShots; ++i)
	{
		Drift = FMath::Clamp(Drift + Stream.FRandRange(-1.f, 1.f) * GenHorizontal * 0.6f, -GenHorizontal, GenHorizontal);
		const float Vertical = GenVertical * (1.f + GenVerticalGrowth * FMath::Min(i, 10) / 10.f);
		Pattern.Add(FVector2D(Drift, Vertical));
	}

	MarkPackageDirty();
}

FVector2D URecoilProfile::SamplePattern(int32 ShotIndex) const
{
	if (Pattern.Num() == 0)
	{
		return FVector2D::ZeroVector;
	}
	if (ShotIndex < Pattern.Num())
	{
		return Pattern[ShotIndex];
	}

	const int32 Start = FMath::Clamp(LoopFrom, 0, Pattern.Num() - 1);
	const int32 LoopLength = Pattern.Num() - Start;
	return Pattern[Start + (ShotIndex - Pattern.Num()) % LoopLength];
}
