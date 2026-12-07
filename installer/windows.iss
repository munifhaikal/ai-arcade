#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppName=AI Arcade
AppVersion={#AppVersion}
AppPublisher=AI Arcade
DefaultDirName={localappdata}\AIArcade
DefaultGroupName=AI Arcade
AllowNoIcons=yes
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Output
OutputBaseFilename=AIArcade-Setup-{#AppVersion}
WizardStyle=modern
DisableProgramGroupPage=yes

[Files]
Source: "..\dist\AIArcade\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\AI Arcade"; Filename: "{app}\AIArcade.exe"
Name: "{group}\Uninstall AI Arcade"; Filename: "{uninstallexe}"
Name: "{autodesktop}\AI Arcade"; Filename: "{app}\AIArcade.exe"

[Run]
Filename: "{app}\AIArcade.exe"; Description: "Launch AI Arcade"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\AIArcade');
    if DirExists(DataDir) then
    begin
      if SuppressibleMsgBox(
        'Also remove your saved AI Arcade account database and settings in ' + DataDir + '?',
        mbConfirmation,
        MB_YESNO or MB_DEFBUTTON2,
        IDNO
      ) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
