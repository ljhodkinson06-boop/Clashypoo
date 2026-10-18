#include "RecoilComponent.h"

#include "Engine/Engine.h"
#include "GameFramework/Controller.h"
#include "GameFramework/Pawn.h"
#include "RecoilProfile.h"

URecoilComponent::URecoilComponent()
{
	PrimaryComponentTick.bCanEverTick = true;
}

void URecoilComponent::BeginPlay()
{
	Super::BeginPlay();
	ResetRecoil();
}

void URecoilComponent::SetProfile(URecoilProfile* NewProfile)
{
	Profile = NewProfile;
	ResetRecoil();
}

void URecoilComponent::ResetRecoil()
{
	ShotIndex = 0;
	TimeSinceShot = 1e9f;
	Pending = FVector2D::ZeroVector;
	Recoverable = FVector2D::ZeroVector;
	bHasLastRotation = false;
}

void URecoilComponent::OnShot(const FRecoilModifiers& Modifiers)
{
	if (!Profile)
	{
		return;
	}

	if (TimeSinceShot > Profile->PatternResetTime)
	{
		ShotIndex = 0;
		++BurstCount;
	}

	FVector2D Kick = Profile->SamplePattern(ShotIndex);
	if (ShotIndex == 0)
	{
		Kick *= Profile->FirstShotMultiplier;
	}

	// Deterministic jitter so a server replaying the same shots gets the same result.
	const uint32 Hash = HashCombine(HashCombine(GetTypeHash(Seed), GetTypeHash(BurstCount)), GetTypeHash(ShotIndex));
	FRandomStream Stream(static_cast<int32>(Hash));
	Kick.X += Stream.FRandRange(-1.f, 1.f) * Profile->RandomSpread.X * Modifiers.Spread;
	Kick.Y += Stream.FRandRange(-1.f, 1.f) * Profile->RandomSpread.Y * Modifiers.Spread;

	Kick.X *= Modifiers.Horizontal;
	Kick.Y *= Modifiers.Vertical;

	Pending += Kick;
	OnRecoilShot.Broadcast(Kick, ShotIndex);

	++ShotIndex;
	TimeSinceShot = 0.f;
}

FRecoilModifiers URecoilComponent::CombineModifiers(const FRecoilModifiers& A, const FRecoilModifiers& B)
{
	return A * B;
}

void URecoilComponent::TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction)
{
	Super::TickComponent(DeltaTime, TickType, ThisTickFunction);

	TimeSinceShot += DeltaTime;

	AController* Controller = GetLocalController();
	if (!Profile || !Controller)
	{
		bHasLastRotation = false;
		return;
	}

	const FRotator Current = Controller->GetControlRotation();

	// Anything that changed since our last write is the player's own aim input.
	FVector2D PlayerLook = FVector2D::ZeroVector;
	if (bHasLastRotation)
	{
		const FRotator Delta = (Current - LastAppliedRotation).GetNormalized();
		PlayerLook = FVector2D(Delta.Yaw, Delta.Pitch);
	}

	// 1. Ease the pending kick in (frame-rate independent).
	const double KickAlpha = 1.0 - FMath::Exp(-Profile->KickSpeed * DeltaTime);
	const FVector2D KickStep = Pending * KickAlpha;
	Pending -= KickStep;
	Recoverable += KickStep * Profile->RecoveryFraction;

	// 2. Pulling against the recoil cancels what recovery would hand back.
	Recoverable.X = Consume(Recoverable.X, PlayerLook.X);
	Recoverable.Y = Consume(Recoverable.Y, PlayerLook.Y);

	// 3. Recover once the burst has ended and the kick has settled.
	FVector2D RecoverStep = FVector2D::ZeroVector;
	if (TimeSinceShot > Profile->RecoveryDelay && Pending.SizeSquared() < 1e-6)
	{
		const double RecoverAlpha = 1.0 - FMath::Exp(-Profile->RecoverySpeed * DeltaTime);
		RecoverStep = Recoverable * RecoverAlpha;
		Recoverable -= RecoverStep;
	}

	const FVector2D Step = KickStep - RecoverStep;
	if (Step.IsNearlyZero(1e-6))
	{
		LastAppliedRotation = Current;
	}
	else
	{
		FRotator NewRotation = Current;
		NewRotation.Yaw += Step.X;
		NewRotation.Pitch = FMath::ClampAngle(NewRotation.Pitch + Step.Y, -89.0, 89.0);
		Controller->SetControlRotation(NewRotation);
		LastAppliedRotation = NewRotation;
	}
	bHasLastRotation = true;

	if (bDrawDebug && GEngine)
	{
		GEngine->AddOnScreenDebugMessage(static_cast<uint64>(GetUniqueID()), 0.f, FColor::Yellow,
			FString::Printf(TEXT("Recoil  shot %d  pending (%.2f, %.2f)  recoverable (%.2f, %.2f)  player (%.2f, %.2f)"),
				ShotIndex, Pending.X, Pending.Y, Recoverable.X, Recoverable.Y, PlayerLook.X, PlayerLook.Y));
	}
}

AController* URecoilComponent::GetLocalController() const
{
	const AActor* Owner = GetOwner();
	const APawn* Pawn = Cast<APawn>(Owner);

	// Component may live on a weapon actor that is owned by the pawn.
	if (!Pawn && Owner)
	{
		Pawn = Cast<APawn>(Owner->GetOwner());
	}

	if (!Pawn || !Pawn->IsLocallyControlled())
	{
		return nullptr;
	}
	return Pawn->GetController();
}

double URecoilComponent::Consume(double Owed, double Input)
{
	if (Owed > 0.0 && Input < 0.0)
	{
		return FMath::Max(0.0, Owed + Input);
	}
	if (Owed < 0.0 && Input > 0.0)
	{
		return FMath::Min(0.0, Owed + Input);
	}
	return Owed;
}
