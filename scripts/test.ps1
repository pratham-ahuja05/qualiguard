# Lints and runs the full backend suite against an isolated, temporary PostgreSQL.
# Usage: .\scripts\test.ps1 [pytest arguments]
$compose = @("compose", "-f", "docker-compose.test.yml")
$command = if ($args.Count) { @("pytest") + $args } else { @() }
try {
    docker @compose run --build --rm --quiet-pull tests @command
    $result = $LASTEXITCODE
}
finally {
    docker @compose down --volumes
}
exit $result
