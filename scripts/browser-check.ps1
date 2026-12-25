# Drives the running local stack in headless Chromium. Start it first:
#   docker compose up --build
New-Item -ItemType Directory -Force artifacts | Out-Null
docker build --quiet --tag qualiguard-tools tools | Out-Null
if ($LASTEXITCODE) { exit $LASTEXITCODE }
# Share the web container's network, so the browser uses localhost like a person would.
$web = docker compose ps --quiet web
docker run --rm --network "container:$web" -v "${PWD}/artifacts:/artifacts" qualiguard-tools python browser_check.py
exit $LASTEXITCODE
