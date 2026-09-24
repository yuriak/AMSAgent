# Clinical Knowledge

Clinical Knowledge is external reference material, separate from patient facts.
A manually built snapshot can be reused by both reasoning engines and many cases.
It is selected as reasoning configuration, never added to a PreparedRun or Case
Package. The implementation accepts a curated local directory of supported UTF-8 textual sources.
No knowledge corpus is bundled with the package.

## Install and build

```bash
uv sync --locked --extra knowledge
uv run --no-sync amsagent knowledge build \
  --source ./references --output ./knowledge-build --cache-dir ./model-cache
uv run --no-sync amsagent knowledge search \
  --index ./knowledge-build --cache-dir ./model-cache --local-files-only \
  --query "organism and antimicrobial clinical question" --top-k 3
```

`python -m amsagent knowledge ...` is also supported. Commands work in an installed
wheel outside a source checkout. Build requires a new output directory; select a
new directory to rebuild. There is no implicit build, refresh, live-source check,
web ingestion or background indexing. Search does not run a clinical analysis.
Its JSON output intentionally includes full provenance and diagnostic scores.

The default optional embedding backend is CPU FastEmbed with
`BAAI/bge-small-en-v1.5`. It uses ONNX Runtime, without torch or a local LLM server.
The first initialization downloads model assets; later use can be offline with
`--local-files-only` and the populated cache. Source documents are not sent to an
embedding API. Keep source documents/builds under their applicable access rules.

A build is self-contained with respect to clinical sources and index data. Query
embedding still requires the matching model/backend installation and model cache;
weights are not duplicated into every knowledge build. Model weight/tokenizer
hashes and FastEmbed version are recorded and checked against the query backend.

## Snapshot layout

```text
knowledge-build/
  manifest.json
  documents/          # exact frozen valid source bytes (all supported formats)
  passages.jsonl      # source-faithful text and search representation
  index/
    lexical.json      # local BM25 corpus statistics
    dense.npy         # normalized float32 eligible-passage vectors; no pickle
    passage_ids.json  # ordered row-to-passage mapping for both indexes
```

New builds remain schema 2; existing schema 1/2 snapshots load without requiring
handler metadata. The completion manifest records schema version, timestamp, source digests and
optional front matter, source format/handler version and ingestion diagnostics,
passage count, segmentation configuration, embedding
identity/assets, lexical and RRF settings, and artifact checksums. Its content
identity excludes the timestamp so equivalent deterministic rebuilds have the
same identity. Loading verifies completed artifact integrity, not freshness of the
original source directory. Treat completed snapshots as read-only.

Empty bodies, headings-only shells, invalid UTF-8/front matter and explicit
placeholders such as `__CONTENT_PLACEHOLDER__` are skipped with warnings. Zero valid
documents fails the build. This is simple document validation, not a clinical
quality assessment. Source directories must be curated; arbitrary document prose
is never automatically rewritten as clinical guidance.

## Supported source formats

Extension dispatch uses a small source-handler registry:

| Strategy | Extensions |
|---|---|
| Markdown | `.md`, `.markdown` |
| Delimited table | `.csv`, `.tsv` |
| Plain text | `.txt`, `.text`, `.rst`, `.yaml`, `.yml`, `.toml`, `.json` |

Extensions are case-insensitive. Sources decode as UTF-8/UTF-8-SIG, while frozen
`documents/` retain the exact original bytes, including a BOM and line endings.
Unsupported extensions (including PDF, DOCX, XLSX, HTML and XML) are skipped with
warnings and manifest diagnostics. There is no content sniffing or office/binary
conversion. Curate the source directory before building: supported files in
subdirectories, including editor checkpoint directories, are also sources.

CSV/TSV use standard-library CSV quoting/escaping and logical records, including
quoted multiline cells. The first record must contain nonempty column names,
unique after trimming surrounding whitespace for validation; original header text
and column order remain unchanged. A header-only table, malformed quoting or any
record with the wrong number of cells rejects the whole document, with no partial
row ingestion. Empty physical lines after the header are ignored and counted;
explicit empty cells remain empty values. Standard-library CSV parser limits apply.

Each ordinary record becomes one passage, rendered mechanically as ordered
`field: value` lines (`field:` for an empty value). Numbers, booleans, units and
cell text are not interpreted or normalized. For example:

```text
item: alpha
value: 01.00
comment:
```

Table identities hash the document identity plus the exact ordered header/value
record, without source row numbers or whitespace normalization. Inserting an
unrelated record leaves other IDs stable. Identical logical records share retrieval
identity, even when their CSV quoting differs. Source duplicates remain in the
frozen file; only retrieval passages deduplicate. Per-document diagnostics record
raw record count, unique records/passages, blank lines and oversized rows.

Only a record that individually exceeds the token budget is split. The fallback
prefers paragraph/line/word boundaries, then character boundaries, retaining every
character of its rendered text. Fragment IDs include the complete record identity
and deterministic fragment position/content. The budget includes the filename
prefix; an oversized title or a character that cannot fit rejects the document.
Normal rows are never packed together or split by whole-table chunking.

Plain-text handlers preserve decoded source text with the same lossless bounded
splitting strategy, empty section paths and filename titles. YAML/TOML/JSON are
not parsed or reconstructed; Markdown-like headings/front matter remain literal
text. Empty/explicit-placeholder documents and invalid UTF-8 are rejected.

To add another generic format, extend `knowledge.sources.SOURCE_HANDLERS` with a
`SourceHandler` returning metadata, passages and diagnostics; reuse a handler for
additional extensions where its semantics apply. No filename-specific clinical
parser or ranking behavior is involved.

## Segmentation and passage IDs

Markdown headings (including setext headings) determine section paths. Headings
inside fenced code are not sections. Heading-only parents supply hierarchy to
children. Section text remains source-faithful; `search_text` adds document title
and heading context. Whole sections fitting the budget stay intact; oversized
sections split at block boundaries where possible, then deterministic text
boundaries. The default 384-token budget includes the search prefix and uses the
embedding tokenizer without truncation. Embedding rejects inputs exceeding its
supported budget rather than silently truncating them.

Passages record document title/version/date/URL when supplied, document path,
heading path and exact text. For Markdown, `DOC-...` and `CK-...` identifiers are stable opaque
reference labels derived from document path, section context and normalized text.
They are citation identifiers, not execution IDs. Unchanged sections retain their
identifiers when unrelated sections change. Renaming a source path changes its
document identity. Source text is never replaced by generated summaries.

Section-local passages may require consultation of other sections for shared
notes or definitions. The initial segmenter does not perform cross-section
clinical interpretation or reconstruct cross-references.

## Shared retrieval

`HybridRetriever.search(query, top_k=3)` returns structured `SearchHit` records.
Both engines use the same instance/interface and passage corpus. Baseline:

- Unicode word tokenization and BM25 (`k1=1.5`, `b=0.75`);
- normalized dense vectors and cosine similarity;
- up to 20 candidates per component and reciprocal-rank fusion (`k=60`);
- positive lexical scores and dense scores above the configurable default 0;
- **at most three returned passages per query**, even when a caller requests more;
- deterministic ties resolved by passage ID.

A positive dense score is only a candidate threshold, not a calibrated measure of
clinical relevance. No reranker or vector database is used.

`retrieve_many` remains the raw multi-query utility. It retains at most three queries by default, searches each, merges
with rank fusion, deduplicates by passage ID and caps the final set at eight.
Matched queries and component results remain available for audit. A failed query
preserves prior query records but propagates a distinct retrieval failure; the LLM
uses its approved no-passage fallback.

`EmbeddingBackend` supplies `identity`, `count_tokens`, `embed_documents` and
`embed_query`. An alternative backend can be injected without changing engine
contracts, but must match the selected build. Retrieval configuration and build
identity are bound into the engine/Analysis Run identity.

## LLM integration

```python
from pathlib import Path
from amsagent.knowledge import KnowledgeSnapshot, HybridRetriever
from amsagent.knowledge.embeddings import FastEmbedBackend
from amsagent.engines.llm import LLMReasoningEngine
from amsagent.engines.knowledge_policy import KnowledgePolicy

snapshot = KnowledgeSnapshot.load(Path("knowledge-build"))
embedding = FastEmbedBackend(cache_dir="model-cache", local_files_only=True)
retriever = HybridRetriever(snapshot, embedding)
engine = LLMReasoningEngine(
    task_backend, knowledge=retriever, knowledge_policy=KnowledgePolicy(),
)
```

`task_backend` is the caller's `TaskBackend` implementation. It handles three request
types through `complete(request)`, returning `TaskResponse`:

1. `PreliminaryRequest`: current task, considerations, full context and preliminary
   instructions; return JSON with exactly `preliminary_assessment`,
   `need_retrieval`, `queries`.
2. `RelevanceRequest`: fresh JSON containing the short question, self-contained
   queries and their candidate IDs, plus deduplicated passage title/section/text.
   No Patient Context, preliminary assessment, history or retrieval scores. Return
   exactly one strict boolean judgment per query-passage pair.
3. `TaskRequest`: a new final call with task/context/instructions and optional
   `preliminary_assessment`, `retrieved_knowledge`. Serialize optional fields only
   when present; do not reuse a preliminary chat/session or add other task answers.

With a selected collection, M1/M2/M4/E1/E2 default to `never`; other tasks are
`adaptive`. Policy is separate from clinical task wording and supports overrides.
Without a selected collection and without an explicit policy, the patient-only
configuration uses `never` for all tasks, preserving one final call per task.
Explicit adaptive policy is honored even without a collection, with no passages.

Preliminary output is strict JSON. False ignores queries; true with no usable
queries continues without search. Valid queries retain the first configured
maximum before search deduplication. Malformed output/backend failure permits two
additional attempts by default, then falls back without fabricated assessment.
Zero hits and search failures also continue to final synthesis. Final retries
reuse the same frozen request and do not rerun assessment/search. Final failure
follows the existing task failure behavior.

Usage/call counts include preliminary, relevance, final calls and retries. Each task's private trace is in
`attempt_dir/task_traces/<task>.json`, outside model inputs. It distinguishes
not-requested, no-query, no-collection, zero-hit, retrieval-failure and preliminary
failure states, and records matched passages, queries, ranks and scores. Failed
backend messages are not copied into prompts or telemetry.

## Agent integration

```python
from amsagent.engines.agentic import AgenticReasoningEngine
engine = AgenticReasoningEngine(agent_runner, knowledge=retriever)
```

The runner receives the complete frozen document collection as `knowledge/`,
read-only filesystem permissions, and `request.search_clinical_knowledge(query,
top_k)`. Register that callable as the named tool in the runner's tool interface.
The callback returns clinically formatted text; its underlying structured trace
is written to `attempt_dir/knowledge_search.jsonl` outside the Agent workspace.
The Agent may read files without ever searching; there is no task-level routing
policy on the Agent path. Normal runner/tool activity records direct reads.

Only frozen documents are copied, not manifests, embeddings or index files.
Working copies preserve the built bytes, with per-attempt integrity checks.
As with existing Case Workspace handling, permissions and tamper detection are
for trusted runners, not an OS sandbox against arbitrary hostile code. A sandboxed
runner may map the same frozen documents using its own read-only mount mechanism.

## Model-facing knowledge and reports

A separate resource-backed formatter supplies only query, citation/document ID,
clinical title/version/date/URL, section and passage text. Scores, model/build
identities and diagnostic failure language remain outside model-visible content.
Reference documents must themselves be curated for clinical use; optional front
matter is preserved in the frozen originals.

Instructions distinguish patient facts, revisable working assessment and external
references. Knowledge-supported claims should cite supplied passage IDs or source
document/section identifiers. Citation is encouraged, not required by the unchanged
report structural validator. Task Package 1.2.0 makes only the four approved
consideration movements; all 24 IDs and main questions remain unchanged.


## Retrieval eligibility and snapshot compatibility

Schema 2 builds keep all passages and complete source documents, but exclude
passages under standalone References, Bibliography or Reference List headings from
both candidate indexes. Matching casefolds and collapses heading whitespace along
the section hierarchy. Inline **References:** fields do not exclude clinical rules;
Notes, Remarks, Appendix, Evidence and Further Reading remain eligible.
The manifest records the eligibility policy and indexed count, and the checksummed
row-to-ID mapping defines index membership. Passage IDs remain content-based;
eligibility/index changes change build identity. A bibliography-only collection is
valid but has an empty candidate index. Existing schema 1 snapshots load with their
original behavior for reproduction; explicitly rebuild into a new directory to
activate hygiene. Never modify a completed build in place.

## LLM relevance filtering

Knowledge-enabled LLM reasoning requests up to six internal candidates for each of
at most three queries using `HybridRetriever.candidates`. Ordinary `search` remains
capped at three. One fresh per-task relevance call classifies every query-passage
pair; this orchestration lives outside the shared retriever. It judges whether the
passage helps answer the query, not merely whether terms overlap. The backend uses
the same generation profile as the other LLM calls, including structured-output
mode; local pair-completeness/strict-boolean validation is authoritative.

Two total filter attempts reuse the same frozen input. Invalid JSON/judgments,
incomplete output or retryable service failure can retry. Exhaustion supplies no
knowledge to final synthesis, never unfiltered candidates. Authentication/invalid
configuration remains a terminal runtime error. A valid all-false result is
`no_relevant_passages`, distinct from `filter_failed`.

Accepted pairs retain raw ranking and original rank weights. At most three per
query then enter the existing deterministic merge/dedup, capped at eight. Only
accepted query associations appear in final knowledge. Final retries reuse the
selected evidence. Traces separate raw query results, filter input/attempts/judgments,
accepted/rejected counts, selected IDs and final supplied passages. Filter telemetry
and judgments do not appear in clinical prompts/reports.

Agent search has no LLM filter: it shares the hygiene-aware raw index and still
returns at most three passages, while complete frozen documents remain readable.
The diagnostic queries in resources/examples/retrieval_diagnostics.json name known
EUCAST targets and topics unsupported by that particular collection; they are not
a claim that such medical guidance does not exist elsewhere. No private corpus is
bundled. Relevance classification does not validate a later claim's entailment.
