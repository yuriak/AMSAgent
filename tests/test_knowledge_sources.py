"""Public invented text only: format, losslessness and snapshot compatibility."""

import json

import pytest
from knowledge_fixtures import TinyEmbedding

from amsagent.knowledge import KnowledgeSnapshot, build_knowledge
from amsagent.knowledge.ingestion import SegmentationConfig
from amsagent.knowledge.sources import SOURCE_HANDLERS, delimited_table, plain_text
from amsagent.preparation import canonical_json, digest_bytes


def ingest(handler, name, raw, limit=384):
    return handler(
        name, raw, config=SegmentationConfig(limit), count_tokens=TinyEmbedding().count_tokens
    )


@pytest.mark.parametrize("extension", ["md", "markdown"])
def test_markdown_unchanged_semantics_and_legacy_id(extension):
    handler = SOURCE_HANDLERS["." + extension]
    text = b"# Title\n\n## Topic\n\nBody text.\n"
    result = ingest(handler.ingest, "reference.md", text)
    assert result.passages[0].passage_id == "CK-9d20506f84e0d17411b0"
    assert result.passages[0].text == "## Topic\n\nBody text."
    assert result.passages[0].section_path == ("Title", "Topic")


@pytest.mark.parametrize(
    "ext,raw",
    [
        ("csv", b'item,note,amount,empty\r\nalpha,"one, two\nthree",01.00,\r\n'),
        ("tsv", b'item\tnote\tamount\tempty\r\nalpha\t"one, two\nthree"\t01.00\t\r\n'),
    ],
)
def test_table_logical_rows_order_cells_and_frozen_bytes(tmp_path, ext, raw):
    source = tmp_path / "source"
    source.mkdir()
    name = "table." + ext
    (source / name).write_bytes(b"\xef\xbb\xbf" + raw)
    snap = build_knowledge(source, tmp_path / "built", TinyEmbedding())
    assert len(snap.passages) == 1
    assert snap.passages[0].text == "item: alpha\nnote: one, two\nthree\namount: 01.00\nempty:"
    assert snap.passages[0].section_path == ()
    assert (snap.root / "documents" / name).read_bytes() == b"\xef\xbb\xbf" + raw
    assert snap.manifest["documents"][0]["ingestion"]["raw_row_count"] == 1


def test_table_content_identity_duplicates_and_preceding_insert(tmp_path):
    header = b"item,value\n"
    row = b"alpha, 01.00 \n"
    a = ingest(delimited_table, "table.csv", header + row)
    b = ingest(delimited_table, "table.csv", header + b"beta,2\n" + row + row)
    assert a.passages[0].passage_id == b.passages[1].passage_id == b.passages[2].passage_id
    assert b.diagnostics["raw_row_count"] == 3
    assert b.diagnostics["unique_record_count"] == b.diagnostics["unique_row_passage_count"] == 2
    assert (
        ingest(delimited_table, "table.csv", header + b'"alpha"," 01.00 "\n').passages == a.passages
    )
    for changed in [b"item,value\nalpha,01.00\n", b"value,item\n 01.00 ,alpha\n"]:
        assert (
            ingest(delimited_table, "table.csv", changed).passages[0].passage_id
            != a.passages[0].passage_id
        )
    source = tmp_path / "source"
    source.mkdir()
    (source / "table.csv").write_bytes(header + row + row)
    one = build_knowledge(source, tmp_path / "one", TinyEmbedding())
    two = build_knowledge(source, tmp_path / "two", TinyEmbedding())
    assert len(one.passages) == 1 and one.identity == two.identity
    assert (one.root / "documents/table.csv").read_bytes() == header + row + row


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"TODO",
        b"a,a\n1,2\n",
        b"a, a \n1,2\n",
        b"a,\n1,2\n",
        b"a,b\n1\n",
        b"a,b\n1,2,3\n",
        b"a,b\n",
        b'a,b\n"unclosed,1\n',
    ],
)
def test_bad_table_skips_whole_document_not_partial(tmp_path, raw):
    source = tmp_path / "source"
    source.mkdir()
    (source / "bad.csv").write_bytes(raw)
    (source / "valid.txt").write_text("Valid reference text.")
    with pytest.warns(UserWarning, match="Skipping bad.csv"):
        snap = build_knowledge(source, tmp_path / "built", TinyEmbedding())
    assert [d["path"] for d in snap.manifest["documents"]] == ["valid.txt"]
    assert not (snap.root / "documents/bad.csv").exists()


def test_empty_cells_are_records_blank_lines_are_not():
    result = ingest(delimited_table, "a.csv", b"a,b\n\n,\n")
    assert result.passages[0].text == "a:\nb:"
    assert result.diagnostics["raw_row_count"] == 1
    assert result.diagnostics["blank_line_count"] == 1


def test_tsv_quoted_tab_and_csv_escaped_quote():
    assert (
        ingest(delimited_table, "a.tsv", b'a\tb\n"x\ty"\tz\n').passages[0].text == "a: x\ty\nb: z"
    )
    assert ingest(delimited_table, "a.csv", b'a,b\n"x""y",z\n').passages[0].text == 'a: x"y\nb: z'


def test_pathological_row_lossless_bounded_and_stable():
    value = "  alpha words\n" * 80 + " final  "
    raw = ('item,value\nalpha,"' + value + '"\n').encode()
    result = ingest(delimited_table, "a.csv", raw, 40)
    assert result.diagnostics["oversized_row_count"] == 1
    assert "".join(p.text for p in result.passages) == "item: alpha\nvalue: " + value
    assert all(TinyEmbedding().count_tokens(p.search_text) <= 40 for p in result.passages)
    assert len({p.passage_id for p in result.passages}) == len(result.passages)
    shifted = ingest(
        delimited_table, "a.csv", raw.replace(b"item,value\n", b"item,value\nbeta,other\n"), 40
    )
    assert result.passages == shifted.passages[1:]


@pytest.mark.parametrize("ext", ["txt", "text", "rst", "yaml", "yml", "toml", "json"])
def test_generic_text_no_semantic_reconstruction(tmp_path, ext):
    raw = b'\xef\xbb\xbf---\n# Literal heading\n  key = "01.00"\n\ntrailing  \r\n'
    source = tmp_path / "source"
    source.mkdir()
    (source / ("a." + ext)).write_bytes(raw)
    snap = build_knowledge(source, tmp_path / "built", TinyEmbedding())
    assert len(snap.passages) == 1
    assert snap.passages[0].text == raw.decode("utf-8-sig")
    assert snap.passages[0].section_path == ()
    assert snap.passages[0].document_title == "a." + ext
    assert (snap.root / "documents" / ("a." + ext)).read_bytes() == raw


@pytest.mark.parametrize("raw", [b"\xff", b"\xef\xbb\xbf", b" \n", b"__CONTENT_PLACEHOLDER__"])
@pytest.mark.parametrize("ext", ["txt", "tsv", "markdown"])
def test_invalid_empty_placeholder_consistent(tmp_path, raw, ext):
    source = tmp_path / "source"
    source.mkdir()
    (source / ("bad." + ext)).write_bytes(raw)
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="No valid"):
        build_knowledge(source, tmp_path / "built", TinyEmbedding())


def test_generic_text_split_preserves_all_characters():
    text = (" first\n\nsecond " + ("abcdefghij" * 10) + "  \r\n") * 12
    result = ingest(plain_text, "a.txt", text.encode(), 25)
    assert "".join(p.text for p in result.passages) == text
    assert all(TinyEmbedding().count_tokens(p.search_text) <= 25 for p in result.passages)


@pytest.mark.parametrize("schema", [1, 2])
def test_legacy_manifest_without_handler_fields_loads(tmp_path, schema):
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.md").write_text("# Title\n\nText.")
    snap = build_knowledge(source, tmp_path / "built", TinyEmbedding())
    manifest = snap.manifest.copy()
    manifest["schema_version"] = schema
    for doc in manifest["documents"]:
        for field in ("source_format", "handler", "ingestion", "passage_count"):
            doc.pop(field)
    if schema == 1:
        manifest.pop("eligibility")
        manifest.pop("indexed_passage_count")
    manifest["build_id"] = digest_bytes(
        canonical_json(
            {k: v for k, v in manifest.items() if k not in {"created_at", "build_id"}}
        ).encode()
    )
    (snap.root / "manifest.json").write_text(json.dumps(manifest))
    loaded = KnowledgeSnapshot.load(snap.root)
    assert loaded.passages == snap.passages


def test_unsupported_extensions_reported(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "valid.MARKDOWN").write_text("Actual text.")
    for ext in ("pdf", "docx", "xlsx", "html", "xml", "bin"):
        (source / ("unsupported." + ext)).write_bytes(b"decodable bytes still unsupported")
    with pytest.warns(UserWarning, match="Unsupported source extension"):
        snap = build_knowledge(source, tmp_path / "built", TinyEmbedding())
    assert len(snap.manifest["skipped"]) == 6
    assert [p.name for p in (snap.root / "documents").iterdir()] == ["valid.MARKDOWN"]


async def test_mixed_snapshot_llm_and_agent_consumption(prepared, tasks, tmp_path):
    import stat

    from test_knowledge_engines import Backend, run_engine

    from amsagent.engines.agentic import AgenticReasoningEngine
    from amsagent.engines.knowledge_policy import KnowledgePolicy
    from amsagent.engines.llm import TaskRequest
    from amsagent.execution import RunExecutor
    from amsagent.knowledge import HybridRetriever
    from amsagent.knowledge.formatting import format_knowledge
    from amsagent.testing.backends import DeterministicAgentRunner

    source = tmp_path / "source"
    source.mkdir()
    raw = b"item\tvalue\nalpha\t01.00\n"
    (source / "reference.tsv").write_bytes(raw)
    snap = build_knowledge(source, tmp_path / "built", TinyEmbedding())
    retriever = HybridRetriever(snap, TinyEmbedding())
    backend = Backend(
        output={
            "preliminary_assessment": "Assess the provided evidence.",
            "need_retrieval": True,
            "queries": ["alpha"],
        }
    )
    policy = KnowledgePolicy(default="never", overrides=(("F4", "adaptive"),))
    await run_engine(tmp_path / "llm", prepared, tasks, backend, retriever, policy)
    request = next(r for r in backend.requests if isinstance(r, TaskRequest) and r.task.id == "F4")
    assert snap.passages[0].text in request.retrieved_knowledge
    for private in ("ordered-records", "raw_row_count", snap.identity):
        assert private not in request.retrieved_knowledge

    (source / "reference.tsv").write_text("changed live source")

    class Inspect(DeterministicAgentRunner):
        async def run(self, request):
            path = request.workspace / "knowledge/reference.tsv"
            assert path.read_bytes() == raw
            assert not path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
            assert request.search_clinical_knowledge("alpha", 3) == format_knowledge(
                retriever.search("alpha")
            )
            return await super().run(request)

    engine = AgenticReasoningEngine(Inspect(), knowledge=retriever)
    executor = RunExecutor(tmp_path / "agent")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed" and result.validation.valid
    snap.verify()
