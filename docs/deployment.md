# Portable deployment

See the [operator configuration guide](configuration.md) for editable templates,
apply commands, precedence and startup troubleshooting.

For a new Linux installation, run `bash scripts/install.sh`, then
`bash scripts/start.sh`. The installer creates `amsagent.toml` and
`configs/annotation.json` without overwriting existing files. For a manually managed
environment, copy `amsagent.example.toml` to `amsagent.toml`. The configuration directory is
the deployment root. Relative configuration paths resolve there, never against
the command's working directory. A default installation contains:

```text
amsagent.toml
data/
  application/       # registry, managed imports, PreparedRuns, Analyses and Jobs
  case_packages/     # optional incoming package collection
  clinical_knowledge/
  embedding_cache/
```

```bash
amsagent app --deployment amsagent.toml init
amsagent app --deployment amsagent.toml serve
```

Without `--root` or `--deployment`, `app` looks for `./amsagent.toml`.
`app --root ./application ...` remains available without a deployment file.
The optional `--root` overrides the configured Application path. An explicitly
configured Application records a relative binding to its TOML so local Workers
can use the same resource locations. It contains no model-facing information.

## References and Clinical Knowledge

New Application-owned records use relative references (`prepared/<case-id>`,
`runs/<analysis-id>`, `jobs/<job-id>/status.json`). Runtime resolution rejects
traversal and symlink escapes. Import uses a verified managed package copy;
the original upload can subsequently be removed.

Knowledge settings support these references:

- `resource://clinical_knowledge/references`: relative to that configured root;
- `resource://embedding_cache/.`: the configured CPU embedding cache;
- `resource://NAME/subdirectory`: an entry in `[external]`;
- `deployment://subdirectory`: relative to the configuration directory;
- `application://subdirectory`: relative to the Application root.

Ordinary relative resource paths are also configuration-relative (Application-relative
in direct `--root` mode). Explicit absolute external mounts are allowed and stay
absolute when no configured resource root represents them. Missing resources fail
explicitly. `[external]` records locations; it does not import source data or grant
an Agent filesystem access. `case_packages` is an optional storage convention;
CLI import accepts explicit filenames/directories.

An Analysis freezes the knowledge build identity independently of its logical
location. Opening a different snapshot at that location fails verification.
`[knowledge].default_build` supplies a directory beneath `clinical_knowledge` for
Management bulk submissions unless saved Application defaults override it.
Direct `analysis-create` accepts an explicit knowledge configuration; it does not
implicitly change an existing Analysis or enable retrieval. See [Knowledge](knowledge.md).

## Move a deployment

1. Stop `serve`, CLI schedulers and all Workers; reconcile running Jobs first.
2. Back up the complete deployment, including SQLite, all managed artifacts,
   knowledge builds and configuration. Treat it as sensitive clinical storage.
3. Move/copy the complete deployment; keep relative directory relationships intact.
4. Update deliberately external absolute mounts in TOML if necessary.
5. Reopen with `amsagent app --deployment /new/location/amsagent.toml serve`.

Reports, annotations, attempt history, identifiers and hashes stay unchanged.
If moving only the Application rather than the complete deployment, supply its
new `--root` and the intended `--deployment` explicitly to rebind the configuration.
Do not modify sealed Analysis/Worker JSON to change paths.

## Existing roots with absolute paths

Normalize while stopped, before moving where possible:

```bash
amsagent app --root /current/application migrate-paths
```

For an already moved legacy root:

```bash
amsagent app --root /new/application --deployment /new/amsagent.toml \
  migrate-paths --from-root /old/application
```

The command validates package/PreparedRun/Run/Worker identities, backs up registry
and operational settings under `backups/paths-*`, then normalizes managed records.
It saves an explicit old-root mapping in `path-migration.json`. Sealed historical
Analysis configurations and Worker files retain their original bytes and hashes;
readers verify these before resolving locations. Running Jobs block migration.
Keep the compatibility map with the Application. Repeating normalization preserves
IDs and evidence and creates another backup.

External old resources must be mapped deliberately in TOML, for example:

```toml
[legacy_resources]
"/old/shared/references" = "resource://clinical_knowledge"
"/old/shared/embedding-cache" = "resource://embedding_cache"
```

Do not map a filesystem root or substitute strings in sealed files. A build-ID
mismatch is an integrity failure, not a path problem. Inspect/restore the correct
snapshot instead. Backups preserve the previous registry and settings; keep a
complete pre-move backup as well. Restore only while stopped, alongside its
matching artifacts/configuration.

## Current result deployments

A review deployment may consolidate selected current results into a separate writable
Application while retaining the original experiment artifacts. Sealed Analysis,
Run, Attempt and report files must remain byte-identical. Resource relocation is
explicit: the existing `legacy_resources` TOML table also maps recorded **current**
external resource locations to configured logical resources. Its name does not
imply support for superseded runtime or task formats. Knowledge build identity is
still verified; arbitrary filesystem-root mappings are rejected.

Review uses the installed current engines and Task Package. It does not reconstruct
historical runtimes or bypass identity checks. Browsing, annotation and Diagnostics
need local evidence and Knowledge resources, but no live inference endpoint.
Imported endpoint records should be disabled until an operator configures a current
endpoint for new execution; sealed historical endpoint snapshots remain unchanged.

For selected-result deployments, an Analysis registry projection may set
`review_selected: false` for retained execution history. Default Analysis listings
omit these records; `listing("analyses", include_history=True)` includes them for
scheduling/audit. A selected Analysis can record `previous_analysis_ids` for related
executions of the same case and current configuration. Diagnostics verifies their
case, PreparedRun, engine options, task, Knowledge and model profile relationships,
then offers an execution selector. These registry links never rewrite sealed runs.
Do not label an unrelated or differently configured execution as a retry.

Review responses include `review_status` with safe `code` and `message` fields:
`ready`, `report_unavailable`, `resource_unavailable`, `integrity_failure`, or
`invalid_report`. Failure states keep `reviewable` false and disable annotation;
no raw exception, credential or filesystem path is exposed. Diagnostics remains
separately accessible where its own evidence can be verified.

## Editable annotation forms

The local installer creates `configs/annotation.json` from the complete shipped
example. Enable it explicitly in the deployment TOML:

```toml
[annotation]
file = "configs/annotation.json"
```

The path resolves relative to that TOML, including custom deployments and relocated
project directories. The file contains `schemas` and `mapping` (`default`, `groups`,
`tasks`); per-task mapping overrides group mapping, which overrides the default.
Fields support required flags, options and declarative `visible_when` conditions.
The existing annotation schema validator applies; malformed or missing configured
files fail explicitly. Restart after changing the TOML path; edits to the JSON are
read when a new annotation is opened.

An explicit file takes precedence over embedded `annotation_configuration` in
Application settings **for new records**. Without a file, existing embedded settings
and the packaged default continue to work. Saved annotations retain their frozen
schema, response, revisions and lifecycle; editing the file never changes them.
Forms are for human review and are not sent to the clinical model.


## Local installation lifecycle

`install.sh` installs only the locked base application with project-contained uv,
managed Python 3.12 and caches. Bootstrap Python is used only to acquire/run uv;
no global pip, shell-profile modification, Node build, model download or model server
is performed. User-provided compatible endpoints are configured through Settings.
Optional extras are selected explicitly, for example `bash scripts/install.sh --extra knowledge`.
The existing API clients are part of the base lock; Torch/vLLM are not required.

`start.sh` uses the installed environment only and starts the existing local
Application Scheduler/Endpoint manager on loopback. Both scripts resolve their own
project path, so they can be invoked from another working directory. Explicit
`--deployment FILE` is interpreted relative to the caller; paths inside FILE remain
relative to FILE. Startup never installs missing extras or launches a model.
Stop the server before rerunning installation; keep configuration/data backups before
upgrading. An install failure reports its stage and preserves existing configs/data.
Development/release builds still use `scripts/build_release.sh`; users launch the
tracked production frontend without npm. Linux only; no Windows/macOS support claim.
