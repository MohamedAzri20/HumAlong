# Adds "HumAlong (source)" to the Desktop and the Start menu for running HumAlong from this folder.
# The installed app (HumAlong-Setup.exe) has its own "HumAlong" shortcuts; the different name
# keeps the two apart. Old "HumAlong" shortcuts that point to this folder are removed.
$root   = $PSScriptRoot
$target = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $target)) { Write-Host 'Run setup.bat first.'; exit 1 }
$shell  = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
foreach ($dir in $places) {
    $old = Join-Path $dir 'HumAlong.lnk'
    if (Test-Path $old) {
        $o = $shell.CreateShortcut($old)
        if ($o.TargetPath -eq $target) { Remove-Item $old -Force }
    }
    $lnk = $shell.CreateShortcut((Join-Path $dir 'HumAlong (source).lnk'))
    $lnk.TargetPath       = $target
    $lnk.Arguments        = '"' + (Join-Path $root 'app.py') + '"'
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation     = (Join-Path $root 'icon.ico') + ',0'
    $lnk.Description      = 'HumAlong, run from its source folder'
    $lnk.Save()
}
Write-Host 'Added "HumAlong (source)" to your Desktop and Start menu.'
