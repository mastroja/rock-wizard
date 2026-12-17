; RockWizard-Setup.exe. Built by installer\build.py with Inno Setup 6 (https://jrsoftware.org/isdl.php).
; It copies the app in (about 70 MB), asks which game you play, then runs install.ps1 in a visible window
; to fetch Python, PyTorch, the packages and the models, and makes Start menu and desktop shortcuts.
; No admin rights needed: it installs for the current user.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6E2A2B6C-5A0B-4C1E-9D5E-7B7C5C1D0A11}
AppName=RockWizard
AppVersion={#AppVersion}
AppPublisher=RockWizard
AppPublisherURL=https://rockwizard.org
DefaultDirName={localappdata}\Programs\RockWizard
DefaultGroupName=RockWizard
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=out
OutputBaseFilename=RockWizard-Setup-{#AppVersion}
SetupIconFile=..\rockwizard.ico
UninstallDisplayIcon={app}\rockwizard.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ExtraDiskSpaceRequired=12000000000
UsePreviousAppDir=yes

[Files]
Source: "stage\app\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\RockWizard"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "rockwizard.pyw"; WorkingDir: "{app}"; IconFilename: "{app}\rockwizard.ico"
Name: "{autodesktop}\RockWizard"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "rockwizard.pyw"; WorkingDir: "{app}"; IconFilename: "{app}\rockwizard.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Put a RockWizard shortcut on the desktop"; Flags: unchecked

[Run]
; the heavy part, in a window so you can watch it. -Game comes from the page below.
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\install.ps1"" -Dir ""{app}"" -Game {code:GameChoice}"; \
  StatusMsg: "Downloading and setting up Python, PyTorch and the models (a window shows the progress; this takes a while)..."; Flags: waituntilterminated
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "rockwizard.pyw"; WorkingDir: "{app}"; Description: "Open RockWizard now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; made by install.ps1 after the files were copied; your songs, settings (~\.rockwizard.json) and profile stay
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\tools\sepenv"
Type: filesandordirs; Name: "{app}\.install"
Type: filesandordirs; Name: "{app}\models\whisper"
Type: filesandordirs; Name: "{app}\models\sep"
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\data"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
var
  GamePage: TInputOptionWizardPage;

procedure InitializeWizard;
begin
  GamePage := CreateInputOptionPage(wpSelectDir, 'Your game',
    'Which game do you play?',
    'RockWizard makes charts for them. It will look for the game on this PC and set up song folders. You can change this later in Settings.',
    False, False);   { checkboxes: you can play both }
  GamePage.Add('YARG');
  GamePage.Add('Clone Hero');
  GamePage.Values[0] := True;
end;

function GameChoice(Param: String): String;
begin
  if GamePage.Values[0] and GamePage.Values[1] then Result := 'both'
  else if GamePage.Values[1] then Result := 'clonehero'
  else if GamePage.Values[0] then Result := 'yarg'
  else Result := 'none';
end;
