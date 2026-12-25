# Usage: .\scripts\render-report.ps1 phase-1
param([Parameter(Mandatory)][string]$Name)
docker build --quiet --tag qualiguard-tools tools | Out-Null
if ($LASTEXITCODE) { exit $LASTEXITCODE }
docker run --rm -v "${PWD}/docs:/docs" qualiguard-tools python render_report.py "/docs/interview/$Name.md"
exit $LASTEXITCODE
