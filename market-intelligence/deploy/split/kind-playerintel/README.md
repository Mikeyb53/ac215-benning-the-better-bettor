# Local PlayerIntel ingestion and askMike

This opt-in extends the [kind development setup](../kind-dev/README.md). It
requires the dedicated PlayerIntel RAG corpus and bucket, migration 011/012,
database permissions, a Gemini model, Google credentials, and publisher
permission to process and display bounded feed excerpts. It uses live,
billable Vertex AI and Cloud Storage services; the CronJob runs only while the
local kind cluster is running.

The local development configuration created for `ac215-l3d-labs` uses:

- Dedicated corpus: `projects/473303516748/locations/us-west1/ragCorpora/4611686018427387904`
- Dedicated private staging bucket: `ac215-l3d-labs-playerintel-rag-dev`
- Gemini model: `gemini-2.5-flash` in `us-east1`
- Database: `ac215-l3d-labs:us-east1:l3d-labs-database-dev` / `bettor_db`

The `mi-playerintel-ai` Kubernetes Secret supplies `GEMINI_MODEL`,
`RAG_CORPUS_RESOURCE_NAME` (the separate analyst corpus, for the separation
check), `PLAYERINTEL_RAG_CORPUS`, `PLAYERINTEL_RAG_BUCKET`, and
`PLAYERINTEL_FRONTEND_URL`. Do not reuse the analyst corpus. The application
uses the local impersonated ADC Secret described in the development setup;
it contains refresh credentials and must be kept on a trusted machine.

## Manual validation before scheduling

Run from `market-intelligence/deploy/split`, after setting the isolated
`KUBECONFIG` and creating the development Secrets:

```bash
python3 kind-playerintel/create_ai_secret.py
kubectl kustomize kind-playerintel --load-restrictor LoadRestrictionsNone \
  | kubectl --context kind-bettor-local apply -f -
kubectl --context kind-bettor-local -n mi-development create job \
  --from=cronjob/mi-playerintel-ingest playerintel-manual
kubectl --context kind-bettor-local -n mi-development wait \
  --for=condition=complete job/playerintel-manual --timeout=1200s
kubectl --context kind-bettor-local -n mi-development logs job/playerintel-manual
```

The job reads the current feed window, extracts claims, writes to the
development database and synchronizes bounded evidence to the dedicated
corpus. It skips unchanged completed articles; individual failures and
remaining RAG backlog cause a nonzero exit. Do not retry blindly on failure.
Review counts, permissions, source policy, and model quality before scheduling.

To expose askMike after validation, apply `kind-playerintel-ready`; it enables
the subscriber chat POST in addition to the previously approved Gameplan
preview and save routes. Each chat requires real subscriber authorization and
consumes the database-backed budget. It returns insufficient evidence when no
current indexed claims match the selected game.

The CronJob remains suspended in the base manifest. After manual validation
and scheduling approval, apply the separate `kind-playerintel-scheduled`
overlay to enable the six-hour UTC schedule. Reapplying `kind-playerintel`
or `kind-playerintel-ready` suspends it again.

```bash
kubectl kustomize kind-playerintel-scheduled --load-restrictor LoadRestrictionsNone \
  | kubectl --context kind-bettor-local apply -f -
```
