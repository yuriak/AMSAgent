"""ContextHelpers domain preparation."""

from __future__ import annotations

import re
from typing import Any

import pandas as pd


class ContextHelpers:
    @staticmethod
    def _ensure_datetime(series: pd.Series | None) -> pd.Series:
        if series is None:
            return pd.Series(dtype="datetime64[ns]")
        return pd.to_datetime(series, errors="coerce")

    @classmethod
    def _sample_time(cls, df: pd.DataFrame) -> pd.Series:
        st = cls._ensure_datetime(df["charttime"] if "charttime" in df.columns else None)
        sd = cls._ensure_datetime(df["chartdate"] if "chartdate" in df.columns else None)

        if len(st) == 0 and len(sd) == 0:
            return pd.Series(index=df.index, dtype="datetime64[ns]")

        out = st.copy() if len(st) > 0 else pd.Series(pd.NaT, index=df.index)
        if len(sd) > 0:
            out = out.reindex(df.index).fillna(sd.reindex(df.index))
        return out

    @classmethod
    def _store_time(cls, df: pd.DataFrame) -> pd.Series:
        out = cls._ensure_datetime(df["storetime"] if "storetime" in df.columns else None)
        if len(out) == 0:
            return pd.Series(index=df.index, dtype="datetime64[ns]")
        return out.reindex(df.index)

    @staticmethod
    def _normalize_comment(x: Any) -> str:
        if pd.isna(x):
            return ""
        return str(x).strip().upper()

    @classmethod
    def _is_no_growth_comment(cls, cmt: str) -> bool:
        c = cls._normalize_comment(cmt)
        return ("NO GROWTH" in c) or ("NOGROWTH" in c.replace(" ", ""))

    @classmethod
    def _is_gram_comment(cls, cmt: str) -> bool:
        c = cls._normalize_comment(cmt)
        return ("GRAM" in c) and (not cls._is_no_growth_comment(c))

    @staticmethod
    def _safe_unique_str_list(series: pd.Series) -> list[str]:
        vals = series.dropna().astype(str).map(str.strip)
        vals = vals[vals != ""]
        return sorted(vals.unique().tolist())

    @staticmethod
    def _first_nonnull(series: pd.Series) -> Any:
        s = series.dropna()
        return s.iloc[0] if len(s) > 0 else None

    @staticmethod
    def _copy_df(df: pd.DataFrame | None) -> pd.DataFrame | None:
        return None if df is None else df.copy()

    @staticmethod
    def _time_window(
        df: pd.DataFrame,
        time_col: str,
        ref_time: Any,
        delta: pd.Timedelta,
        *,
        include_start: bool = True,
        include_end: bool = True,
        ascending: bool = True,
    ) -> pd.DataFrame:
        if df.empty or ref_time is None or pd.isna(ref_time) or time_col not in df.columns:
            return pd.DataFrame(columns=df.columns)

        start = pd.to_datetime(ref_time) - delta
        mask = df[time_col].notna()
        mask &= df[time_col] >= start if include_start else df[time_col] > start
        mask &= df[time_col] <= ref_time if include_end else df[time_col] < ref_time
        out = df[mask].copy()
        if not out.empty:
            out = out.sort_values(time_col, ascending=ascending)
        return out

    def _get_reference_time(self, *candidates: Any) -> Any:
        for cand in candidates:
            if cand is not None and pd.notna(cand):
                return pd.to_datetime(cand)
        return None

    def _anchor_value(self, anchor_name: str | None) -> Any:
        if anchor_name is None:
            return None
        value = getattr(self.anchor, anchor_name, None)
        return pd.to_datetime(value) if value is not None and pd.notna(value) else None

    def _reference_time_for(self, policy_key: str, *fallback_order: str) -> Any:
        order = []
        policy_anchor = self.anchor_policy.get(policy_key)
        if policy_anchor:
            order.append(policy_anchor)
        order.extend(fallback_order)

        seen = set()
        candidates = []
        for name in order:
            if name and name not in seen:
                seen.add(name)
                candidates.append(self._anchor_value(name))
        return self._get_reference_time(*candidates)

    def _set_frame(self, key: str, df: pd.DataFrame) -> pd.DataFrame:
        self._raw[key] = df.copy()
        return df

    @staticmethod
    def _normalize_text_ws(text: Any) -> str:
        if text is None or pd.isna(text):
            return ""
        text = str(text).replace("\r\n", "\n").replace("\r", "\n")
        return text

    @classmethod
    def _extract_allergies_next_line(cls, text: Any) -> str | None:
        """
        Only extract the immediate next line after the heading 'Allergies:'.
        Do not parse or split the allergy content.
        """
        text = cls._normalize_text_ws(text)
        if not text:
            return None

        lines = text.split("\n")
        for i, line in enumerate(lines):
            if re.match(r"^\s*Allergies:\s*$", line, flags=re.IGNORECASE):
                if i + 1 < len(lines):
                    next_line = lines[i + 1].strip()
                    return next_line if next_line else None
                return None
        return None
