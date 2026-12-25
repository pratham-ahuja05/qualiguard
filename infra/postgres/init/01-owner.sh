#!/bin/sh
# Runs once, when the local data volume is first created.
# The schema owner is deliberately NOT a superuser, which matches hosted
# PostgreSQL. A superuser would silently bypass every grant we want to prove.
set -eu
psql -v ON_ERROR_STOP=1 -v owner_password="$OWNER_DB_PASSWORD" \
  --username "$POSTGRES_USER" --dbname postgres <<'SQL'
CREATE ROLE qg_owner LOGIN CREATEROLE PASSWORD :'owner_password';
CREATE DATABASE qualiguard OWNER qg_owner;
SQL
