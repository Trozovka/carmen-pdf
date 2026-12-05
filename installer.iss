; Inno Setup script -- wraps the PyInstaller --onedir build output into
; a single installer .exe. This is the ONLY file that should ever be
; attached to a GitHub Release or handed to a Gumroad buyer: a portable
; onefile .exe re-extracts itself to a temp folder on every launch
; (very slow startup), while an installed onedir app launches fast on
; every run after the one-time install.
[Setup]
AppId={{2F1E7E2A-6C6B-4B0A-9B2C-9C6E2E9F6B10}}
AppName=Simple PDF Editor
AppVersion=1.1.0
AppPublisher=John Winsome Munar
AppPublisherURL=https://captainmunar.com
DefaultDirName={autopf}\Simple PDF Editor
DefaultGroupName=Simple PDF Editor
UninstallDisplayIcon={app}\SimplePdfEditor.exe
Compression=lzma2
SolidCompression=yes
OutputDir=installer_output
OutputBaseFilename=SimplePdfEditorSetup
SetupIconFile=assets\app.ico
PrivilegesRequired=admin
DisableProgramGroupPage=yes
; DisableDirPage defaults to "no" -- the wizard already shows the
; directory-selection page, letting the user browse to a different
; drive (e.g. D:) instead of just accepting the C: default.
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "dist\SimplePdfEditor\*"; DestDir: "{app}"; Flags: recursesubdirs
; Microsoft's small (~2MB) Evergreen bootstrapper for the WebView2
; Runtime -- downloaded fresh by CI right before this script compiles
; (see .github/workflows/build.yml). The app is unusable without this
; runtime present: pywebview's WebView2 backend fails to initialize
; completely silently if it's missing (see main.py's _setup_logging
; comment) -- the window just sits there blank forever with no error,
; which is exactly the "not responding at launch" bug this fixes.
Source: "MicrosoftEdgeWebView2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

; The app's own output folder -- lives under the user's real Documents
; folder (matches app/output_paths.py's own resolution via
; SHGetKnownFolderPath, so this shortcut and the folder the app
; actually writes to are guaranteed to be the same place), deliberately
; OUTSIDE {app} so uninstalling/reinstalling the app never risks
; deleting the user's edited PDFs. uninsneveruninstall means the
; uninstaller will never remove this folder or its contents, no matter
; what's in it.
[Dirs]
Name: "{userdocs}\Simple PDF Editor Output"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\Simple PDF Editor"; Filename: "{app}\SimplePdfEditor.exe"
Name: "{autodesktop}\Simple PDF Editor"; Filename: "{app}\SimplePdfEditor.exe"
Name: "{autodesktop}\Simple PDF Editor Output"; Filename: "{userdocs}\Simple PDF Editor Output"

[Run]
Filename: "{tmp}\MicrosoftEdgeWebView2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Check: not IsWebView2RuntimeInstalled; Flags: waituntilterminated
Filename: "{app}\SimplePdfEditor.exe"; Description: "Launch Simple PDF Editor"; Flags: nowait postinstall skipifsilent

[Code]
// Checks the registry key the WebView2 Runtime's own installer writes
// (both the per-machine and per-user locations, since Evergreen can
// land in either depending on how it was previously installed) --
// documented by Microsoft for exactly this "detect before install"
// use case. If present, skip re-running the bootstrapper.
function IsWebView2RuntimeInstalled: Boolean;
var
  Version: String;
  ClientKey: String;
begin
  ClientKey := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result :=
    RegQueryStringValue(HKLM64, ClientKey, 'pv', Version) or
    RegQueryStringValue(HKLM32, ClientKey, 'pv', Version) or
    RegQueryStringValue(HKCU, ClientKey, 'pv', Version);
end;
