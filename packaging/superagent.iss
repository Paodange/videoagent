#define MyAppName "SuperAgent"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "SuperAgent"
#define MyAppExeName "SuperAgent.exe"

[Setup]
AppId={{B373432B-C458-48D7-B0D9-D52648DD7458}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\SuperAgent
DefaultGroupName=SuperAgent
OutputDir=..\dist\installer
OutputBaseFilename=SuperAgent-Setup-{#MyAppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UninstallDisplayIcon={app}\SuperAgent.exe

[Files]
Source: "..\dist\SuperAgent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SuperAgent 设置"; Filename: "{app}\SuperAgent.exe"
Name: "{group}\SuperAgent 命令行"; Filename: "{app}\SuperAgent-CLI.exe"
Name: "{group}\卸载 SuperAgent"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SuperAgent"; Filename: "{app}\SuperAgent.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "其他选项:"

[Run]
Filename: "{app}\SuperAgent.exe"; Description: "启动 SuperAgent 首次配置"; Flags: nowait postinstall skipifsilent
