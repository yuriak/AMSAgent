# Synthetic core demonstration

From an installed AMSAgent environment:

```bash
python -m amsagent demo --engine both --output ./demo-output
```

The fixture is bundled in the package at `resources/examples/case.json`, so this
command also works outside a source checkout. All identifiers and records are
invented. The source contains a later record that is excluded at the caller's
specified review time.

One preparation creates a fixed snapshot. Two separate Analysis Runs consume
that same snapshot through the LLM and Agentic paths. Both reports must contain
all 24 canonical task sections and pass the shared structural validator.

Both backends are deterministic test implementations. The LLM backend consumes
the compiled document; the agent runner inspects actual workspace files, writes
an inspection summary to scratch, and writes its whole report. Neither performs
clinical reasoning, calls a model, executes untrusted code, or provides treatment
advice. Their output is evidence of software integration only.

Use a new output directory for each demonstration. Existing output is never
overwritten.
