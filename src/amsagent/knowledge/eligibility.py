"""Conservative section-based eligibility; source text is never removed."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EligibilityConfig:
    excluded_headings: tuple[str, ...] = ("references", "bibliography", "reference list")
    version: str = "section-heading-1"

    def allows(self, passage):
        return not any(
            " ".join(heading.split()).casefold() in self.excluded_headings
            for heading in passage.section_path
        )
