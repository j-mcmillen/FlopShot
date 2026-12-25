"""Plug and Play data of the cameras from PowerShell (Get-PnpDevice).

This gives the USB instance path, the USB port (location) and the parent USB device of each
camera. No extra Python package is necessary.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from typing import Any

_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
function Prop($id, $key) {
    if (-not $id) { return $null }
    $p = Get-PnpDeviceProperty -InstanceId $id -KeyName $key
    if ($p) { return $p.Data } else { return $null }
}
$rows = @()
foreach ($d in Get-PnpDevice -PresentOnly -Class Camera,Image) {
    $parent = Prop $d.InstanceId 'DEVPKEY_Device_Parent'
    $rows += [pscustomobject]@{
        name = $d.FriendlyName
        instance_id = $d.InstanceId
        class = $d.Class
        status = "$($d.Status)"
        location = Prop $d.InstanceId 'DEVPKEY_Device_LocationInfo'
        location_paths = @(Prop $d.InstanceId 'DEVPKEY_Device_LocationPaths')
        parent = $parent
        parent_location = Prop $parent 'DEVPKEY_Device_LocationInfo'
        parent_location_paths = @(Prop $parent 'DEVPKEY_Device_LocationPaths')
        bus_reported_name = Prop $parent 'DEVPKEY_Device_BusReportedDeviceDesc'
    }
}
ConvertTo-Json -InputObject @($rows) -Depth 4 -Compress
"""


def encoded_script() -> str:
    """The script for -EncodedCommand: base64 of UTF-16LE. No quoting problems."""
    return base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")


def parse_output(text: str) -> list[dict[str, Any]]:
    """Parse the JSON of the PowerShell script. Accepts one object or a list.

    A UTF-8 byte order mark (U+FEFF) at the start is ignored: json.loads refuses it.
    """
    text = text.strip().lstrip("\ufeff").strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    rows: list[dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        for key in ("location_paths", "parent_location_paths"):
            paths = row.get(key)
            if paths is None:
                row[key] = []
            elif isinstance(paths, str):
                row[key] = [paths]
            else:
                row[key] = [p for p in paths if p]
        rows.append(row)
    return rows


def list_cameras(timeout_s: float = 60.0) -> list[dict[str, Any]]:
    """The present camera devices. Raises RuntimeError if PowerShell fails."""
    if sys.platform != "win32":
        raise RuntimeError("Get-PnpDevice is available on Windows only")
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script()],
        capture_output=True,
        timeout=timeout_s,
        encoding="utf-8",
        errors="replace",
        check=False,
        # The app with no terminal (flopshot-app) must not show a console window (issue #422).
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"PowerShell exit code {completed.returncode}: {completed.stderr.strip()}"
        )
    return parse_output(completed.stdout)
