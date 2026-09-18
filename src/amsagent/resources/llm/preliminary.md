Assess the supplied clinical question and considerations using the full patient record.
Identify the key relevant patient-specific evidence, material uncertainty or missing information, and a preliminary clinical interpretation. This is working analysis, not a final clinician-facing answer.

Decide whether external clinical references are needed to address the question. If so, formulate focused natural-language clinical search queries. Use only the clinical detail needed for a useful search; omit patient identifiers.

Return only a JSON object with exactly these fields:
- "preliminary_assessment": a string containing the evidence, uncertainty and preliminary interpretation;
- "need_retrieval": a boolean;
- "queries": an array of natural-language search strings, empty when external references are not needed.

Each query must be understandable independently: include the clinical concept and relevant organism, antimicrobial, syndrome or decision context. Do not refer to “this patient”, earlier text or an unstated result. Include only necessary clinical detail, without patient identifiers.
