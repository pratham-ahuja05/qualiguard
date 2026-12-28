# Redraws docs/deployment-diagram.svg from the Mermaid source in docs/architecture.md.
New-Item -ItemType Directory -Force artifacts | Out-Null
docker build --quiet --tag qualiguard-tools tools | Out-Null
if ($LASTEXITCODE) { exit $LASTEXITCODE }
docker run --rm -v "${PWD}/docs:/docs" -v "${PWD}/artifacts:/artifacts" qualiguard-tools python render_diagram.py
exit $LASTEXITCODE
