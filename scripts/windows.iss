[Setup]
AppId=huangpuxianzhu.PPTFontChecker
AppName=PPT Font Checker
AppVersion={#Version}
AppPublisher=huangpuxianzhu
AppPublisherURL=https://github.com/huangpuxianzhu/ppt-font-checker
DefaultDirName={localappdata}\Programs\PPTFontChecker
DefaultGroupName=PPT Font Checker
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\PPTFontChecker\PPTFontChecker.exe
CloseApplications=no

[Files]
Source: "{#Kit}\*"; DestDir: "{app}"; Excludes: "*.command"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\PPT Font Checker"; Filename: "{app}\PPTFontChecker\PPTFontChecker.exe"; WorkingDir: "{app}"
Name: "{group}\Chrome and MCP files"; Filename: "{app}"
Name: "{group}\Uninstall PPT Font Checker"; Filename: "{uninstallexe}"
