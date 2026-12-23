#!/bin/sh
# One-off set-up for the Docker Compose stack (Phase 9a, ADR-035); run by the `init` service before the app starts.
# Safe to run again: migrations, the API role, sync and the RAG index are idempotent, and the sample data (definitions,
# users, change requests, activity) is loaded only into an empty database, so a re-run never overwrites definitions
# changed through approved change requests. Secrets come from the environment; nothing is printed.
set -eu
cli() { python -m datahub_ai "$@"; }

cli db migrate
cli db create-api-role

if [ ! -f local_data/mock_uc/unity_catalog.json ]; then
  python -m scripts.metadata.init_mock_uc            # [Simulated] Unity Catalog (file-based mock provider)
fi

defs=$(python -c "
from datahub_ai.db import DbSettings, connect
with connect(DbSettings.from_env()) as c:
    print(c.execute('SELECT count(*) FROM table_definitions').fetchone()[0])")

if [ "$defs" = "0" ]; then
  echo "Empty database: loading the synthetic sample data"
  cli sync --mode full
  cli definitions import sample_data/data_dictionary.xlsx
  cli publish-jobs enqueue-unsynced
  cli publish-approved
  cli users load sample_data/users.csv
  cli hr load sample_data/hr_employees.csv
  cli change-requests load-sample sample_data/approval_requests.csv
  cli activity load-sample sample_data/user_activity.csv
  cli recommendations generate
else
  echo "Database already has $defs governed table definitions: sample data not reloaded"
  # The simulated HR feed is replaced on every start (ADR-040); it needs the users, which an older database may lack.
  cli hr load sample_data/hr_employees.csv || echo "HR hierarchy not loaded (load the users first)"
  cli sync --mode incremental
fi
cli rag index
echo "Init complete"
