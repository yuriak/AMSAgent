# Application management frontend

React/TypeScript/Vite Application UI. Management routes: Overview, Cases, Analyses,
Settings. `#/analyses/<id>` opens the shared Review (with per-task annotation) / Diagnostics page.
Both engines use one complete report renderer and the same source drawer.

## Develop and build

Use Node 22 and npm for development only:

```bash
npm ci
npm run dev
```

Run an application server on localhost:8000; Vite proxies API requests to it.
Production assets are built into `src/amsagent/resources/web`:

```bash
npm run typecheck
npm run lint
npm test
npm run build
```

Commit the generated assets with frontend changes so a Python source checkout or
sdist can build a complete wheel without installing Node. The npm lockfile fixes
frontend dependency versions. Never edit generated assets directly. Vite's
[production build](https://vite.dev/guide/build) emits hashed asset names.

## Browser tests

```bash
npx playwright install chromium
npm run build
npm run test:e2e
npm run test:e2e:review
```

The harness creates public-safe synthetic MIMIC and ALF packages and a loopback
OpenAI-compatible mock. It runs real Application workers. Python test dependencies
and Adapter extras must be available in `../.venv`. No external model is contacted.
Use a fresh `AMSAGENT_E2E_ROOT` for each independent invocation. By default each invocation creates a fresh temporary directory; remove it after
reviewing the test outputs.

Optional environment variables:

- `AMSAGENT_PYTHON`: interpreter for the installed package under test;
- `AMSAGENT_E2E_ROOT`: temporary fixtures/application directory;
- `AMSAGENT_E2E_PORT`: loopback application port (default 8765);
- `AMSAGENT_BROWSER`: existing Chromium executable instead of Playwright's download.

Only the declarative Annotator ID is stored in browser localStorage; no clinical
records, annotation responses or credentials are stored there. API keys
are entered only in endpoint edit controls; management reads expose a boolean
`has_api_key` and never return the existing key. Closing an edit form discards its
unsaved key. Basic edits preserve all unmodified advanced ModelProfile fields.

Release maintainers can run `scripts/build_release.sh` from the repository to run
npm's locked installation, typecheck, lint, production build and `uv build` in order.
Arguments are forwarded to `uv build`.

The Review browser harness uses two synthetic sources and deterministic LLM/Agent
fixtures. Its default port is 8766. It checks annotations across reload, full-report
scrolling, source drawers, both diagnostic views and resizing.
