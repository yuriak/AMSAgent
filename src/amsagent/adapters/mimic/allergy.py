"""Allergy domain preparation."""

from __future__ import annotations


class Allergy:
    def populate_allergy_context_from_discharge_notes(self):
        df = self._raw["discharge"]
        if df is None:
            raise ValueError("discharge is empty. Call fetch_discharge_note_rows() first.")

        self.allergy.has_data = False
        self.allergy.allergies_present = None
        self.allergy.allergies_text = None
        self.allergy.note_id = None
        self.allergy.note_time = None

        if df.empty:
            return

        text_col = "text"
        sort_col = "storetime"

        df_use = df.copy()
        if sort_col is not None:
            df_use = df_use.sort_values(sort_col, na_position="last")

        chosen_row = None
        chosen_text = ""

        for _, row in df_use.iloc[::-1].iterrows():
            extracted = self._extract_allergies_next_line(row[text_col])
            if extracted is not None:
                chosen_row = row
                chosen_text = extracted
                break

        if chosen_row is None:
            return

        self.allergy.has_data = True
        self.allergy.allergies_text = chosen_text

        if "note_id" in chosen_row.index:
            self.allergy.note_id = chosen_row["note_id"]
        if sort_col is not None and sort_col in chosen_row.index:
            self.allergy.note_time = chosen_row[sort_col]

    def load_allergy_context(self, run_sql):
        self.fetch_discharge_note_rows(run_sql)
        self.populate_allergy_context_from_discharge_notes()
        return self
