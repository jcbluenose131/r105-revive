"""Windows MTP access for the LG 360 CAM via the Shell.Application COM namespace.

The R105 (WPD class "LGE 360 CAM MTP Device") exposes no drive letter, so files are
reached through the shell virtual namespace. Two hard-won quirks are handled here:

1. `$it.Name` on a WPD item does NOT carry the file extension; the real name has to
   be rebuilt from `System.FileExtension`.
2. The device may be powered off (pure charging mode, HID class only) which means the
   namespace entry simply does not exist; callers get `MTP_DEVICE_NOT_FOUND`.

The PowerShell payload is written to a temporary `.ps1` file and executed with
`-NoProfile -ExecutionPolicy Bypass` so no shell quoting rules are involved.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..paths import subprocess_kwargs

PS_SCRIPT = r"""param(
    [Parameter(Mandatory=$true)][ValidateSet("list", "pull", "delete")][string]$Mode,
    [string]$DeviceHint = "360 CAM",
    [string]$DestDir = "",
    [int]$Overwrite = 0,
    [string]$NamesJson = "[]"
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$shell = New-Object -ComObject Shell.Application
$pc = $shell.Namespace(17) # ssfDRIVES (This PC)
$cam = $null
foreach ($item in $pc.Items()) {
    if ($item.Name -like "*$DeviceHint*" -or $item.Name -match "LGR105|360 CAM") {
        $cam = $item
        break
    }
}

if (-not $cam) {
    $err = @{ ok = $false; device = $null; error = "MTP_DEVICE_NOT_FOUND" }
    $err["items"] = @()
    $err | ConvertTo-Json -Depth 5 -Compress
    exit 0
}

$found = New-Object System.Collections.ArrayList
function Walk-MtpFolder($folder, [string]$relPath, [int]$depth) {
    if ($depth -gt 5) { return }
    foreach ($it in $folder.Items()) {
        if ($it.IsFolder) {
            $nextRel = if ($relPath) { "$relPath/$($it.Name)" } else { $it.Name }
            Walk-MtpFolder ($it.GetFolder) $nextRel ($depth + 1)
        } else {
            $ext = [string]$it.ExtendedProperty("System.FileExtension")
            if (-not $ext) {
                $t = [string]$it.Type
                if ($t -match "JPG|JPEG") { $ext = ".jpg" }
                elseif ($t -match "MP4") { $ext = ".mp4" }
            }
            $extLower = $ext.ToLowerInvariant()
            if ($extLower -in @(".mp4", ".jpg", ".jpeg")) {
                $rawSize = $it.ExtendedProperty("System.Size")
                $size = if ($rawSize -ne $null) { [int64]$rawSize } else { 0 }
                $mtime = [string]$it.ExtendedProperty("System.DateModified")
                $fileName = $it.Name
                if (-not $fileName.ToLowerInvariant().EndsWith($extLower)) {
                    $fileName = "$fileName$extLower"
                }
                [void]$found.Add([pscustomobject]@{
                    shell_item = $it
                    name = $fileName
                    rel_path = "$relPath/$fileName"
                    size = $size
                    modified = $mtime
                    ext = $extLower
                })
            }
        }
    }
}

Walk-MtpFolder ($cam.GetFolder) "" 0

if ($Mode -eq "list") {
    $outItems = $found | ForEach-Object {
        $row = @{ name = $_.name; rel_path = $_.rel_path; size = $_.size }
        $row["modified"] = $_.modified
        $row["ext"] = $_.ext
        $row
    }
    @{ ok = $true; device = $cam.Name; items = @($outItems) } | ConvertTo-Json -Depth 5 -Compress
    exit 0
}

if ($Mode -eq "delete") {
    $targetsRaw = ConvertFrom-Json -InputObject $NamesJson
    $cmp = [System.StringComparer]::OrdinalIgnoreCase
    $targetSet = New-Object 'System.Collections.Generic.HashSet[string]' $cmp
    foreach ($t in @($targetsRaw)) {
        if ($t) { [void]$targetSet.Add([string]$t) }
    }
    $delResults = New-Object System.Collections.ArrayList
    foreach ($entry in $found) {
        if ($targetSet.Contains($entry.name) -or $targetSet.Contains($entry.rel_path)) {
            try {
                $entry.shell_item.InvokeVerb("delete")
                [void]$delResults.Add(@{ name = $entry.name; status = "deleted" })
            } catch {
                $errMsg = $_.Exception.Message
                [void]$delResults.Add(@{ name = $entry.name; status = "error"; error = $errMsg })
            }
        }
    }
    @{ ok = $true; device = $cam.Name; items = @($delResults) } | ConvertTo-Json -Depth 5 -Compress
    exit 0
}

New-Item -ItemType Directory -Force -Path $DestDir | Out-Null
$destNs = $shell.Namespace((Resolve-Path $DestDir).Path)
$results = New-Object System.Collections.ArrayList

foreach ($entry in $found) {
    $targetPath = Join-Path $DestDir $entry.name
    if ((Test-Path $targetPath) -and ($Overwrite -eq 0)) {
        $existingSize = (Get-Item $targetPath).Length
        if ($entry.size -le 0 -or $existingSize -eq $entry.size) {
            $skip = @{ name = $entry.name; status = "skipped" }
            $skip["path"] = $targetPath
            $skip["size"] = $existingSize
            [void]$results.Add($skip)
            continue
        }
    }
    if ((Test-Path $targetPath) -and ($Overwrite -ne 0)) {
        Remove-Item -Force $targetPath
    }
    # 16 (Yes to All) + 4 (No progress dialog) + 1024 (No UI on error) = 1044
    $destNs.CopyHere($entry.shell_item, 1044)
    $timeoutSec = [Math]::Max(30, [int]($entry.size / 500000) + 20)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $copiedOk = $false
    $lastSize = -1
    $stableTicks = 0
    while ($sw.Elapsed.TotalSeconds -lt $timeoutSec) {
        if (Test-Path $targetPath) {
            $curSize = (Get-Item $targetPath).Length
            if ($entry.size -gt 0 -and $curSize -ge $entry.size) {
                $copiedOk = $true
                break
            }
            if ($curSize -gt 0 -and $curSize -eq $lastSize) {
                $stableTicks++
                if ($stableTicks -ge 4) { $copiedOk = $true; break }
            } else {
                $stableTicks = 0
            }
            $lastSize = $curSize
        }
        Start-Sleep -Milliseconds 350
    }
    $finalSize = if (Test-Path $targetPath) { (Get-Item $targetPath).Length } else { 0 }
    [void]$results.Add(@{
        name = $entry.name
        status = if ($copiedOk) { "pulled" } else { "timeout" }
        path = $targetPath
        size = $finalSize
    })
}

@{ ok = $true; device = $cam.Name; items = @($results) } | ConvertTo-Json -Depth 5 -Compress
"""

DEVICE_NOT_FOUND = "MTP_DEVICE_NOT_FOUND"


class MtpError(RuntimeError):
    """Raised when the MTP device is unreachable or the shell call failed."""


def _powershell_exe() -> str:
    return shutil.which("powershell.exe") or shutil.which("powershell") or "powershell"


def _run_script(mode, dest_dir=None, overwrite=False, device_hint="360 CAM", names=None):
    tmp_dir = Path(tempfile.mkdtemp(prefix="r105_mtp_"))
    script_path = tmp_dir / "mtp_pull.ps1"
    script_path.write_text(PS_SCRIPT, encoding="utf-8")
    cmd = [
        _powershell_exe(),
        "-Sta",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script_path),
        "-Mode",
        mode,
        "-DeviceHint",
        device_hint,
    ]
    if dest_dir is not None:
        cmd += ["-DestDir", str(dest_dir)]
    if overwrite:
        cmd += ["-Overwrite", "1"]
    if names is not None:
        cmd += ["-NamesJson", json.dumps(list(names), ensure_ascii=False)]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            **subprocess_kwargs(),
        )
    except subprocess.TimeoutExpired as exc:  # pragma: no cover - environment dependent
        raise MtpError("PowerShell MTP call timed out: %s" % exc) from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    stdout = (proc.stdout or "").strip()
    if not stdout:
        raise MtpError(
            "PowerShell MTP call returned no output (rc=%s): %s"
            % (proc.returncode, (proc.stderr or "").strip()[:500])
        )
    try:
        return json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise MtpError("Cannot parse MTP payload as JSON: %s" % stdout[:500]) from exc


def list_mtp_items(device_hint="360 CAM"):
    """Return the raw listing payload for the connected 360 CAM."""
    return _run_script("list", device_hint=device_hint)


def pull_from_mtp(dest_dir, overwrite=False, device_hint="360 CAM"):
    """Copy every .mp4/.jpg/.jpeg from the camera onto dest_dir."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    return _run_script("pull", dest_dir=dest_dir, overwrite=overwrite, device_hint=device_hint)


def delete_mtp_items(names, device_hint="360 CAM"):
    """Delete specified media items from the connected 360 CAM via Shell COM."""
    cleaned = [str(n) for n in (names or []) if str(n).strip()]
    if not cleaned:
        return {"ok": True, "device": None, "items": []}
    return _run_script("delete", device_hint=device_hint, names=cleaned)
