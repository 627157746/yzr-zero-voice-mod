using UnrealBuildTool;

public class ProjectPBZTarget : TargetRules
{
	public ProjectPBZTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.V6;
		IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_7;
		ExtraModuleNames.Add("ProjectPBZ");
	}
}
