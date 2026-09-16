# Development environment

AMSAgent uses uv and an independent CPython 3.12 environment. The installable
core includes deterministic LLM and Agentic test paths. Real model backends
will be added in a later milestone.

## Setup

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and ensure
its executable is on PATH. Then, from this repository:

```bash
uv python install 3.12
uv sync --locked --managed-python --extra bigquery --extra excel
```

This creates `.venv` from a uv-managed Python, not from an activated Conda
environment. Development tools are included by default. Run commands with
`uv run --locked --extra bigquery --extra excel ...` or activate `.venv`.
Keep the same extras on later sync/run commands to retain the desired packages.

On clusters, unload conflicting Anaconda modules before using this environment.
Use `.venv/bin/python` explicitly in jobs. Do not set `PYTHONHOME` or add Conda
site-packages through `PYTHONPATH`. Cluster-specific paths and module names belong
in local deployment configuration, not in the package.

`uv.lock` records exact resolved versions; `.python-version` selects Python 3.12.
To reproduce the environment, use `--locked`. Update dependencies deliberately
with `uv lock --upgrade-package PACKAGE` and verify the resulting lockfile.

## Dependency groups

| Selection | Purpose |
|---|---|
| Core | pandas/NumPy, Jinja2, YAML, Pydantic, LiteLLM API SDK |
| `--extra bigquery` | BigQuery client, Google authentication, Arrow and BigQuery DataFrame types |
| `--extra bigquery-storage` | BigQuery group plus optional Storage API client for larger downloads |
| `--extra excel` | openpyxl for Excel source files |
| Default `dev` group | pytest, pytest-asyncio, Ruff |

To create a minimal API environment, use `uv sync --locked --managed-python
--no-dev`. This is a development environment, not a compatibility environment for
historical prototypes.

Future real LLM calls will use APIs. Torch, vLLM, CUDA packages and local model weights are not
part of this environment. A remote vLLM service can still be accessed through an
API. The future local-inference backend should explicitly raise
`NotImplementedError` until implemented. This milestone provides only explicitly
named deterministic test backends and does not select a real backend implicitly.
Agent framework, web application and notebook dependencies will be selected when
their implementation requirements are known.

## Google authentication and BigQuery

The Google Cloud CLI is a separate user/system tool, not a Python dependency of
AMSAgent. Python client libraries use Application Default Credentials (ADC).
Existing user-level ADC can be reused across virtual environments.

If ADC must be created on a machine without a browser:

```bash
gcloud auth application-default login --no-launch-browser
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```

Do not repeat login when valid ADC already exists: login can overwrite it.
`gcloud auth login` alone does not configure client-library ADC. Avoid setting
`GOOGLE_APPLICATION_CREDENTIALS` when using the default user ADC file; a value
there takes precedence and may select a different identity.

Keep these concerns distinct:

- authenticated Google identity and its PhysioNet dataset access;
- the BigQuery query/job project and billing configuration;
- the ADC quota project and permission to use it;
- dataset-specific access, including MIMIC notes where needed.

Pass the query project through deployment configuration. Do not hard-code a
developer's project into the adapter. Keep credentials, API keys and private
endpoints outside tracked files. Do not mount them into an agent's Case Workspace.

For initial validation, use `SELECT 1` and schema/dry-run checks. Downloading
patient records is not needed to verify environment setup. For the standard
BigQuery group, request REST downloads explicitly:

```python
from google.cloud import bigquery

client = bigquery.Client(project="YOUR_PROJECT_ID")
frame = client.query("SELECT 1 AS value").result().to_dataframe(
    create_bqstorage_client=False,
)
assert frame["value"].tolist() == [1]
```

Storage API acceleration is optional and needs its own API/permission checks.
Authentication success alone does not establish MIMIC dataset authorization.

## Verification

```bash
uv pip check --python .venv/bin/python
uv tree --locked
```

Verify imports and synthetic DataFrame/Excel round trips before live API checks.
Use only synthetic prompts for model connectivity checks. Check Slurm job access
to the same interpreter, ADC and network independently of interactive execution.

The public repository must remain usable without private datasets, cluster
configuration, or the parent development workspace. Local `.venv`, credentials
and generated artifacts are not versioned.

## References

- [uv project environments](https://docs.astral.sh/uv/concepts/projects/sync/)
- [Google ADC](https://docs.cloud.google.com/docs/authentication/provide-credentials-adc)
- [BigQuery Python client](https://docs.cloud.google.com/python/docs/reference/bigquery/latest)
- [PhysioNet access FAQ](https://physionet.org/about/faqs/)
