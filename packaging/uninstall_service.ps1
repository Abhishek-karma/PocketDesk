# Remove the PocketDesk Windows service (admin required).
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
sc.exe stop PocketDesk
sc.exe delete PocketDesk
Write-Host "PocketDesk service removed."
