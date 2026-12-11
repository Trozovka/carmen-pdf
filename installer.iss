; Inno Setup script -- wraps the PyInstaller --onedir build output into
; a single installer .exe. This is the ONLY file that should ever be
; attached to a GitHub Release or handed to a buyer: a portable
; onefile .exe re-extracts itself to a temp folder on every launch
; (very slow startup), while an installed onedir app launches fast on
; every run after the one-time install.
[Setup]
; Carmen PDF was called Kantan PDF in 2.0.0 and Simple PDF Editor up to
; 1.1.0. The AppId is the SAME on purpose: Windows then treats this
; version as an update of the installed program (one entry in "Apps", the
; old one is replaced) and not as a second program. Never change it.
AppId={{2F1E7E2A-6C6B-4B0A-9B2C-9C6E2E9F6B10}}
AppName=Carmen PDF
AppVersion=2.2.0
; shown in the file details of the installer itself
VersionInfoVersion=2.2.0.0
VersionInfoProductName=Carmen PDF
AppPublisher=John Winsome Munar
AppPublisherURL=https://captainmunar.com
; A new install goes to "Carmen PDF". An update stays in the folder the
; user already has (UsePreviousAppDir is on by default).
DefaultDirName={autopf}\Carmen PDF
DefaultGroupName=Carmen PDF
; The Start menu entry gets the new name on an update too.
UsePreviousGroup=no
UninstallDisplayIcon={app}\CarmenPDF.exe
Compression=lzma2
SolidCompression=yes
OutputDir=installer_output
OutputBaseFilename=CarmenPDFSetup
SetupIconFile=assets\app.ico
WizardSmallImageFile=assets\installer-small.bmp
PrivilegesRequired=admin
DisableProgramGroupPage=yes
; DisableDirPage defaults to "no" -- the wizard already shows the
; directory-selection page, letting the user browse to a different
; drive (e.g. D:) instead of just accepting the C: default.
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

; What 1.x and 2.0.0 left behind: the old program files, their Start menu
; folders and their desktop shortcuts. The bundled libraries are cleared so no file of an
; older version stays in the folder. The user's settings (%APPDATA%) and
; the output folder in Documents are NOT touched here.
[InstallDelete]
Type: files; Name: "{app}\SimplePdfEditor.exe"
Type: files; Name: "{app}\KantanPDF.exe"
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{group}\Simple PDF Editor.lnk"
Type: filesandordirs; Name: "{commonprograms}\Simple PDF Editor"
Type: filesandordirs; Name: "{userprograms}\Simple PDF Editor"
Type: files; Name: "{autodesktop}\Simple PDF Editor.lnk"
Type: files; Name: "{commondesktop}\Simple PDF Editor.lnk"
Type: files; Name: "{userdesktop}\Simple PDF Editor.lnk"
Type: files; Name: "{group}\Kantan PDF.lnk"
Type: filesandordirs; Name: "{commonprograms}\Kantan PDF"
Type: filesandordirs; Name: "{userprograms}\Kantan PDF"
Type: files; Name: "{autodesktop}\Kantan PDF.lnk"
Type: files; Name: "{commondesktop}\Kantan PDF.lnk"
Type: files; Name: "{userdesktop}\Kantan PDF.lnk"

[Files]
; ignoreversion: every file is replaced, also when the installed one
; carries the same version number. Without it a newer build of the SAME
; version left the old CarmenPDF.exe in place ("Same version.
; Skipping." in the Setup log) beside the new pages of the program.
Source: "dist\CarmenPDF\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"
Source: "THIRD-PARTY-NOTICES.md"; DestDir: "{app}"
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
; A computer that already has "Kantan PDF Output" or "Simple PDF Editor
; Output" keeps it: the app goes on saving there (app/output_paths.py has
; the same rule), so no second, empty folder is made and the desktop
; shortcut the user already has still points to the right place.
[Dirs]
Name: "{userdocs}\Carmen PDF Output"; Flags: uninsneveruninstall; Check: not OldOutputFolderExists

[Icons]
Name: "{group}\Carmen PDF"; Filename: "{app}\CarmenPDF.exe"
Name: "{autodesktop}\Carmen PDF"; Filename: "{app}\CarmenPDF.exe"
Name: "{autodesktop}\Carmen PDF Output"; Filename: "{userdocs}\Carmen PDF Output"; Check: not OldOutputFolderExists

[Run]
Filename: "{tmp}\MicrosoftEdgeWebView2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Check: not IsWebView2RuntimeInstalled; Flags: waituntilterminated
Filename: "{app}\CarmenPDF.exe"; Description: "Start Carmen PDF"; Flags: nowait postinstall skipifsilent

[Code]
function OldOutputFolderExists: Boolean;
begin
  Result := (DirExists(ExpandConstant('{userdocs}\Kantan PDF Output'))
      or DirExists(ExpandConstant('{userdocs}\Simple PDF Editor Output')))
    and not DirExists(ExpandConstant('{userdocs}\Carmen PDF Output'));
end;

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
