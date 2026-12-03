; Inno Setup script for Jisr  (build: iscc packaging\windows\installer.iss)
#define AppVersion "1.0.0"

[Setup]
AppId={{6B2E9A4C-3F1D-4E8B-9C2A-71A5D0E4B1F3}
AppName=Jisr
AppVerName=Jisr {#AppVersion}
AppVersion={#AppVersion}
AppPublisher=Hassan Al-Amoudi
AppPublisherURL=https://hadtcs.com
AppSupportURL=https://hadtcs.com
AppContact=0575566369
DefaultDirName={autopf}\Jisr
DefaultGroupName=Jisr
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=Jisr-Setup-{#AppVersion}
SetupIconFile=..\..\assets\icon.ico
UninstallDisplayIcon={app}\Jisr.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=yes

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
arabic.Autostart=تشغيل جسر تلقائياً مع بدء ويندوز
english.Autostart=Start Jisr automatically with Windows
arabic.LaunchNow=تشغيل جسر الآن
english.LaunchNow=Launch Jisr now

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:Autostart}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\Jisr\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Jisr"; Filename: "{app}\Jisr.exe"
Name: "{group}\{cm:UninstallProgram,Jisr}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Jisr"; Filename: "{app}\Jisr.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
  ValueName: "Jisr"; ValueData: """{app}\Jisr.exe"" --minimized"; Tasks: autostart; \
  Flags: uninsdeletevalue

[Run]
; Allow Jisr through the Windows firewall on home/work networks (TCP 24850 + UDP 24851)
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Jisr"""; \
  Flags: runhidden waituntilterminated
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Jisr"" dir=in action=allow program=""{app}\Jisr.exe"" enable=yes profile=private,domain"; \
  Flags: runhidden waituntilterminated
Filename: "{app}\Jisr.exe"; Description: "{cm:LaunchNow}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Jisr"""; \
  Flags: runhidden waituntilterminated; RunOnceId: "JisrFirewall"
