"""Only clinical source provenance crosses the model-facing boundary."""

from importlib.resources import files

from jinja2 import Environment, StrictUndefined


def format_knowledge(hits):
    if not hits:
        return ""
    template = files("amsagent").joinpath("resources/knowledge/passages.md.j2").read_text()
    return (
        Environment(undefined=StrictUndefined, autoescape=False)
        .from_string(template)
        .render(hits=hits)
    )
