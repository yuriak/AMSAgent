# Bundled core example

From an installed AMSAgent environment:

```bash
python -m amsagent demo --engine both --output ./demo-output
```

The example source is bundled at `resources/examples/case.json`, so the command also works outside a source checkout.

One preparation creates a fixed patient snapshot. Two separate Analysis Runs consume that same snapshot through the LLM and Agentic paths. Both reports contain all 24 clinical task sections and pass the shared structural validator.

Use a new output directory for each invocation; existing output is not overwritten.
