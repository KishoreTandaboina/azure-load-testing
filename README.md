# JMeter load tests on Azure Load Testing

Everything needed to run a load test lives in this repo (test plan, settings, pass/fail criteria), so nothing depends on configuration saved in the Azure portal. Running it in Azure Pipelines fails the build when the criteria are breached and publishes an HTML report.

```
azure-pipelines.yml              Validate -> run each test in Azure Load Testing -> publish report
pipelines/templates/             Per-test job template
scripts/
  validate_tests.py              Static checks (JMX is valid XML, env vars declared, testId matches folder)
  resolve_environment.py         Turns environments/<env>.json into task inputs
  generate_report.py             results CSV -> self-contained report.html (no CDN, works offline)
  run-local.ps1                  Smoke-run a test on your machine with JMeter
tests/<test>/
  <test>.jmx                     JMeter plan; no hard-coded host or load shape
  config.yaml                    Azure Load Testing config: defaults, failureCriteria, autoStop
  environments/<env>.json        Per-environment overrides (host, users, duration, engine count)
```

## How settings flow

`config.yaml` defaults < `environments/<env>.json` < pipeline run. The JMX reads every value through `${__P(name, <environment variable>)}`. Azure Load Testing passes `env` values as environment variables, and `run-local.ps1` passes them as `-J` properties, so the same JMX runs in both places.

Each (test, environment) pair becomes its own Azure Load Testing test (`<test>-<env>`), so dev and staging runs and history never overwrite each other.

Total users = `threads` x `engineInstances`.

## One-time setup per client

1. Install the [Azure Load Testing extension](https://marketplace.visualstudio.com/items?itemName=AzloadTest.AzloadTesting) in the Azure DevOps organization.
2. Create an Azure Load Testing resource.
3. Create an Azure Resource Manager service connection and give its service principal the **Load Test Contributor** role on that resource.
4. In `azure-pipelines.yml`, set the `serviceConnection`, `loadTestResource` and `resourceGroup` parameter defaults (or override them when you run the pipeline).
5. Create a pipeline from `azure-pipelines.yml` and run it.

## Run it

Pipelines > Run pipeline > choose the environment and the tests (list of folder names under `tests/`). The run produces:

- the Azure Load Testing run, linked from the task log, with server-side metrics if you add `appComponents`
- artifact `report-<test>-<env>`: `report.html` (open this one), `summary.md` (also shown on the run summary tab), `raw/` (JMeter CSV) and `azure-dashboard/` (Azure's own report, when provided)
- a failed run if any `failureCriteria` entry is met, and the report is still published

To run on a schedule, uncomment `schedules:` in `azure-pipelines.yml`.

## Add a test for a client application

1. Copy `tests/sample-website` to `tests/<new-test>` and rename the JMX. The folder name is the test id: lowercase letters, digits, `_` or `-`.
2. Build or record the plan in JMeter. Keep the host, protocol, port and load shape as variables (see the sample's User Defined Variables and thread group), and use clear request names without spaces, since criteria refer to them.
3. In `config.yaml`, set `testPlan`, declare every environment variable the JMX reads, and set realistic `failureCriteria` from the client's SLAs.
4. Create `environments/<env>.json` for each target environment.
5. Add the folder name to the `tests` parameter default, or pick it when you run the pipeline.

`python scripts/validate_tests.py` checks 2 to 4, and the pipeline runs it first.

CSV data files and JMeter fragments go in the same folder and are listed under `configurationFiles` in `config.yaml`. Reference them by file name only.

## Secrets

Never put credentials in the JMX or JSON files. Either store them in Azure Key Vault and reference them in `config.yaml` under `secrets` (with `keyVaultReferenceIdentity`), or keep them in Azure DevOps secret variables and add this input to the `AzureLoadTest@1` step in `pipelines/templates/load-test-job.yml`:

```yaml
secrets: |
  [{ "name": "apiToken", "value": "$(apiToken)" }]
```

In the JMX, read them with a User Defined Variable set to `${__GetSecret(apiToken)}`. That function only exists inside Azure Load Testing, so use a test-only token when you smoke-run locally.

## Run locally first

Install Java and Apache JMeter 5.6+, then keep your per-machine values in a git-ignored settings file:

```powershell
Copy-Item local.settings.example.json local.settings.json   # then edit jmeterHome etc.
./scripts/run-local.ps1
```

`local.settings.json`:

| Key             | Meaning                                                                                            |
| --------------- | -------------------------------------------------------------------------------------------------- |
| `jmeterHome`  | JMeter install folder (contains `bin/`). Falls back to the `JMETER_HOME` environment variable. |
| `test`        | Folder name under `tests/`                                                                       |
| `environment` | `environments/<name>.json` to apply (default `dev`)                                            |
| `parameters`  | Any `env` value the JMX reads (`threads`, `durationSeconds`, `domain`, ...)                |

Precedence, lowest to highest: `config.yaml` defaults, `environments/<env>.json`, `local.settings.json` parameters, then command-line arguments:

```powershell
./scripts/run-local.ps1 -Environment staging -Override @{ threads = 3 }
./scripts/run-local.ps1 -SettingsFile C:\clients\acme\local.json
./scripts/run-local.ps1 -Test sample-website -Environment dev -Override @{ threads = 1; durationSeconds = 20 }
```

Results and `report.html` are written to `results/<test>-<env>/`.

## Notes

- The sample targets `jmeter.apache.org`. Replace it with an application you are allowed to load test before raising `threads` or `engineInstances`.
- Private endpoints: add `subnetId` (and optionally `publicIPDisabled`) to `config.yaml`. See the [test configuration YAML reference](https://learn.microsoft.com/azure/load-testing/reference-test-config-yaml).
