import json
from dataclasses import asdict

import numpy as np
import pytest
from knowledge_fixtures import TinyEmbedding, collection, knowledge

from amsagent.knowledge import HybridRetriever, KnowledgeSnapshot, RetrievalConfig, build_knowledge
from amsagent.knowledge.formatting import format_knowledge
from amsagent.knowledge.ingestion import SegmentationConfig, passages_for, read_document
from amsagent.knowledge.lexical import lexical_scores
from amsagent.knowledge.retrieval import retrieve_many
from amsagent.preparation import InputIntegrityError


def test_snapshot_freezes_sources_and_is_reproducible(tmp_path):
    source = collection(tmp_path / "source")
    backend = TinyEmbedding()
    first = build_knowledge(source, tmp_path / "first", backend)
    second = build_knowledge(source, tmp_path / "second", backend)
    assert first.identity == second.identity
    assert first.passages == second.passages
    assert first.manifest["embedding"] == backend.identity
    assert first.manifest["segmentation"]["version"]
    assert first.manifest["lexical"]["algorithm"] == "BM25"
    assert first.manifest["hybrid"]["max_per_query"] == 3
    assert first.manifest["created_at"]
    p = first.passages[0]
    assert p.passage_id.startswith("CK-") and p.document_version == "2"
    assert p.source_url == "https://example.org/reference"
    assert p.document_date == "2026-01" and p.section_path == ("Reference Alpha", "First topic")
    assert p.text in (source / "alpha.md").read_text()
    original = (source / "alpha.md").read_bytes()
    (source / "alpha.md").write_text("Changed source after explicit build.")
    loaded = KnowledgeSnapshot.load(first.root)
    assert (loaded.root / "documents/alpha.md").read_bytes() == original
    with pytest.raises(FileExistsError):
        build_knowledge(source, first.root, backend)


@pytest.mark.parametrize(
    "body",
    [
        "__CONTENT_PLACEHOLDER__",
        "# Only a heading\n",
        "---\ntitle: Empty\n---\n",
        "TODO",
        "\n<!-- nothing -->\n",
    ],
)
def test_placeholder_and_zero_valid_failure(tmp_path, body):
    source = tmp_path / "source"
    source.mkdir()
    (source / "empty.md").write_text(body)
    with pytest.warns(UserWarning, match="Skipping"), pytest.raises(ValueError, match="No valid"):
        build_knowledge(source, tmp_path / "empty-build", TinyEmbedding())
    assert not (tmp_path / "empty-build").exists()
    (source / "good.md").write_text("# Reference\n\nActual reference body.")
    with pytest.warns(UserWarning, match="Skipping"):
        snapshot = build_knowledge(source, tmp_path / "good-build", TinyEmbedding())
    assert len(snapshot.manifest["documents"]) == 1
    assert not (snapshot.root / "documents/empty.md").exists()


def test_invalid_utf8_frontmatter_and_optional_metadata(tmp_path):
    source = collection(tmp_path / "source")
    (source / "invalid.md").write_bytes(b"\xff\xfe")
    (source / "bad-metadata.md").write_text("---\n- wrong\n---\nActual content.")
    with pytest.warns(UserWarning):
        snapshot = build_knowledge(source, tmp_path / "build", TinyEmbedding())
    assert len(snapshot.manifest["skipped"]) == 2
    assert any(p.document_version is None for p in snapshot.passages)


def test_generic_segmentation_size_and_stable_ids():
    raw = (
        "# Reference\n\nOverview paragraph.\n\n## A\n\n"
        + ("clinical paragraph words. " * 45)
        + "\n\n- Item one.\n- Item two.\n\n## B\n\nDistinct body."
    ).encode()
    meta, body = read_document(raw)
    config = SegmentationConfig(max_tokens=50)
    backend = TinyEmbedding()
    passages = passages_for(
        "reference.md", meta, body, config=config, count_tokens=backend.count_tokens
    )
    assert len(passages) > 3
    assert all(backend.count_tokens(p.search_text) <= 50 for p in passages)
    assert any(p.section_path == ("Reference", "B") for p in passages)
    assert any("- Item one.\n- Item two." in p.text for p in passages)
    assert all(p.text in body for p in passages)
    again = passages_for(
        "reference.md", meta, body + "\n", config=config, count_tokens=backend.count_tokens
    )
    assert [p.passage_id for p in passages] == [p.passage_id for p in again]
    changed = passages_for(
        "reference.md",
        meta,
        body.replace("Distinct body.", "Changed body."),
        config=config,
        count_tokens=backend.count_tokens,
    )
    assert [p.passage_id for p in passages[:-1]] == [p.passage_id for p in changed[:-1]]
    assert passages[-1].passage_id != changed[-1].passage_id


def test_headings_inside_code_not_sections_and_setext_supported():
    body = "Reference\n=========\n\nText here.\n\n```text\n# This is code\n```\n\nActual topic\n------------\n\nTopic body."
    result = passages_for(
        "a.md", {}, body, config=SegmentationConfig(), count_tokens=TinyEmbedding().count_tokens
    )
    assert len(result) == 2
    assert result[1].section_path == ("Reference", "Actual topic")
    assert "# This is code" in result[0].text


def test_snapshot_integrity_and_no_symlinks(tmp_path):
    source, retriever = knowledge(tmp_path)
    (retriever.snapshot.root / "documents/alpha.md").write_text("tampered")
    with pytest.raises(InputIntegrityError):
        KnowledgeSnapshot.load(retriever.snapshot.root)
    (source / "link.md").symlink_to(source / "renal.md")
    with pytest.raises(InputIntegrityError):
        build_knowledge(source, tmp_path / "other", TinyEmbedding())


def test_shared_hybrid_ranks_caps_and_model_view(tmp_path):
    _, retriever = knowledge(tmp_path)
    lexical = lexical_scores(retriever.lexical, "renal")
    assert retriever.snapshot.passages[int(np.argmax(lexical))].document_path == "renal.md"
    hits = retriever.search("semantic synonym")
    assert hits and hits[0].lexical_rank is None and hits[0].dense_rank == 1
    assert "alpha" in hits[0].passage.text
    hits = retriever.search("alpha ampicillin", top_k=999)
    assert len(hits) == 3 and hits == retriever.search("alpha ampicillin", top_k=999)
    for hit in hits:
        expected = sum(
            1 / (60 + rank) for rank in [hit.lexical_rank, hit.dense_rank] if rank is not None
        )
        assert hit.fused_score == pytest.approx(expected)
    text = format_knowledge(hits)
    for term in ["fused_score", "dense_rank", "embedding", "build_id", retriever.snapshot.identity]:
        assert term not in text
    assert all(hit.passage.passage_id in text and hit.passage.text in text for hit in hits)
    assert retriever.search("unrelated") == ()
    assert retriever.search("  ") == ()
    with pytest.raises(ValueError):
        RetrievalConfig(max_per_query=4)


def test_multi_query_deduplicates_caps_and_records(tmp_path):
    _, retriever = knowledge(tmp_path)
    hits, records = retrieve_many(
        retriever, ["alpha", "alpha", "ampicillin", "renal"], max_queries=2, max_total_passages=2
    )
    assert len(records) == 2 and all(len(r["results"]) <= 3 for r in records)
    assert len(hits) == 2 and len({h.passage.passage_id for h in hits}) == 2
    assert any(len(h.matched_queries) == 2 for h in hits)
    assert [asdict(h) for h in hits] == [
        asdict(h)
        for h in retrieve_many(retriever, ["alpha", "ampicillin"], max_total_passages=2)[0]
    ]


def test_embedding_identity_and_shape_validation(tmp_path):
    _, retriever = knowledge(tmp_path)
    backend = TinyEmbedding()
    backend.identity = {"model": "other"}
    with pytest.raises(ValueError, match="match the build"):
        HybridRetriever(retriever.snapshot, backend)
    backend = TinyEmbedding()
    backend.embed_query = lambda text: np.zeros(3)
    invalid = HybridRetriever(retriever.snapshot, backend)
    with pytest.raises(ValueError, match="Zero"):
        invalid.search("alpha")


def test_cli_build_and_search(tmp_path, monkeypatch, capsys):
    from amsagent.__main__ import main

    source = collection(tmp_path / "source")
    monkeypatch.setattr("amsagent.knowledge.cli.FastEmbedBackend", lambda *a, **kw: TinyEmbedding())
    monkeypatch.setattr(
        "sys.argv",
        [
            "amsagent",
            "knowledge",
            "build",
            "--source",
            str(source),
            "--output",
            str(tmp_path / "build"),
        ],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["passages"] > 0
    monkeypatch.setattr(
        "sys.argv",
        ["amsagent", "knowledge", "search", "--index", str(tmp_path / "build"), "--query", "alpha"],
    )
    assert main() == 0
    results = json.loads(capsys.readouterr().out)
    assert len(results) == 3 and results[0]["passage"]["text"]
    assert results[0]["fused_score"] > 0


def test_partial_multi_query_failure_retains_provenance(tmp_path):
    from amsagent.knowledge.retrieval import RetrievalFailure

    _, retriever = knowledge(tmp_path)
    original = retriever.search

    def search(query, top_k=3):
        if query == "fail":
            raise RuntimeError("private endpoint must not enter telemetry")
        return original(query, top_k)

    retriever.search = search
    with pytest.raises(RetrievalFailure) as error:
        retrieve_many(retriever, ["alpha", "fail"])
    assert error.value.records[0]["results"]
    assert error.value.records[1] == {
        "query": "fail",
        "status": "failure",
        "error_type": "RuntimeError",
    }
    assert "private endpoint" not in str(error.value)


def test_malformed_embedding_build_leaves_no_completed_output(tmp_path):
    source = collection(tmp_path / "source")
    backend = TinyEmbedding()
    backend.embed_documents = lambda texts: np.zeros((len(texts), 3))
    with pytest.raises(ValueError, match="Zero"):
        build_knowledge(source, tmp_path / "build", backend)
    assert not (tmp_path / "build").exists()
