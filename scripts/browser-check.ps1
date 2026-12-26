# Drives the real UI in headless Chromium, on a separate Compose project with its own
# data and the test model. Your running stack, its quota and any model key are not used.
New-Item -ItemType Directory -Force artifacts | Out-Null
docker build --quiet --tag qualiguard-tools tools | Out-Null
if ($LASTEXITCODE) { exit $LASTEXITCODE }
# An empty env file, so values in .env cannot change this check.
$empty = New-TemporaryFile
$stack = "compose", "-p", "qualiguard-browser", "--env-file", $empty.FullName,
    "-f", "docker-compose.yml", "-f", "docker-compose.browser.yml"
try {
    docker @stack up --build --detach --wait --quiet-pull
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    # Share the web container's network, so the browser uses localhost like a person would.
    $web = docker @stack ps --quiet web
    docker run --rm --network "container:$web" -v "${PWD}/artifacts:/artifacts" qualiguard-tools python browser_check.py
    exit $LASTEXITCODE
}
finally {
    docker @stack down --volumes | Out-Null
    Remove-Item $empty.FullName
}
