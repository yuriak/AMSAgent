<div align="center">

# AMSAgent

**AMSAgent: An End-to-End Framework for Blood-Culture Review and Antimicrobial Stewardship**

[![arXiv](https://img.shields.io/badge/arXiv-2612.03028-b31b1b.svg)](https://arxiv.org/abs/2612.03028)

[Paper](https://arxiv.org/abs/2612.03028) · [PDF](https://arxiv.org/pdf/2612.03028) · [BibTeX](#citation) · **Video (coming soon)**

[Code](https://github.com/yuriak/AMSAgent) · [Apache 2.0 License](LICENSE)

</div>

## Overview

AMSAgent supports antimicrobial stewardship review following a positive blood
culture. Source-specific adapters organize patient evidence for either task-level
**LLM Reasoning** or case-level, tool-using **Agentic Reasoning**. Both answer the
same 24 clinical questions and produce a shared Clinical Review Report. A browser
interface brings together patient evidence, clinical-reference citations and
clinician annotations for review.

## System architecture

![AMSAgent system architecture](assets/architecture.png)

MIMIC and ALF reference adapters prepare a Compiled Patient Context and Case
Workspace. Both reasoning modes can consult a separately built Clinical Knowledge
collection. Shared structural validation makes reports available for human review.

## Demo / interface

![AMSAgent clinical review interface](assets/interface.png)

The paper's selected interface view shows patient evidence alongside the report,
with knowledge citations and per-task annotation supporting clinician review.
Source Data and Diagnostics provide access to the underlying records and execution
evidence.

## Quick start

On **Linux**, with Bash, Git, a bootstrap `python3` and network access:

```bash
git clone https://github.com/yuriak/AMSAgent.git
cd AMSAgent
bash scripts/install.sh
bash scripts/start.sh
```

Open **http://127.0.0.1:8000**:

1. In **Settings**, configure your separately managed OpenAI-compatible model
   endpoint and its advertised model ID (example: `http://127.0.0.1:8001/v1`).
2. In **Cases**, upload an included [fictional Case Package](examples/cases/README.md).
3. Select cases, choose LLM or Agentic Reasoning, and run an Analysis.
4. Open the completed Analysis to review evidence, inspect citations and annotate
   clinical tasks. **Save and Leave** preserves drafts; **Submit** submits them.

The installer creates a project-local Python/uv environment and seeds editable
configuration files without overwriting existing edits. No model weights or model
server are installed or started. The base app requires no GPU or Torch; Agentic
tools additionally require working **Bubblewrap/user namespaces**. Missing sandbox
support does not prevent UI or LLM use. Node is needed only for frontend development.

For editable model/reasoning templates, CLI imports and Knowledge setup, follow the
[configuration guide](docs/configuration.md). Optional installation extras are
`--extra knowledge`, `--extra excel`, `--extra bigquery`, and `--extra bigquery-storage`;
repeat your desired extra flags on reinstall. Use `bash scripts/start.sh --port 8080`
or `--deployment /path/site.toml` when needed. The launcher binds loopback.

## Configuration and documentation

| Topic | Guide |
| --- | --- |
| Complete operator templates, apply commands and precedence | [Configuration](docs/configuration.md) |
| Management, CLI/API, Review, Annotation and Diagnostics | [Application](docs/application.md) |
| Paths, resources and existing-root migration | [Deployment](docs/deployment.md) |
| API profiles, structured output and reasoning controls | [Runtime](docs/runtime.md) |
| CPU FastEmbed knowledge builds and retrieval | [Clinical Knowledge](docs/knowledge.md) |
| Dependencies and BigQuery authentication | [Environment](docs/environment.md) |
| Source-specific preparation | [Adapters](docs/adapters.md) · [Case Packages](docs/case_packages.md) |
| Fictional inputs and deterministic example | [Case examples](examples/cases/README.md) · [Core demo](examples/synthetic/README.md) |
| CSV/JSONL evidence exports | [Exports](docs/exports.md) |
| Contracts and development | [Core](docs/core.md) · [Frontend](frontend/README.md) |

Every Analysis freezes its inputs and inference configuration. Changes to presets
apply to new Analyses; existing reports remain reviewable. The application uses a
local scheduler with global and per-endpoint capacity limits. Model serving and
institution-specific integration remain external.

## Citation

If you use AMSAgent in your research, please cite our paper:

```bibtex
@misc{wang2026amsagentendtoendframeworkbloodculture,
      title={AMSAgent: An End-to-End Framework for Blood-Culture Review and Antimicrobial Stewardship},
      author={Minghan Wang and Ye Bai and Kirsty Sim and Philip Rawson-Harris and Iain Abbott and Yasmeen George},
      year={2026},
      eprint={2612.03028},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2612.03028},
}
```

## License and clinical-use scope

Code is released under the [Apache License, Version 2.0](LICENSE).

AMSAgent is a research/demo system supporting clinician review, not autonomous
treatment decisions. Structural validation checks report consumability, not
clinical correctness. Clinicians must verify generated findings and citations
against the underlying records.

The local application has no authentication/RBAC or distributed scheduler. Keep
clinical records, credentials, exports and licensed knowledge material private,
and deploy within appropriate access controls. Public examples are fictional;
MIMIC and institutional data require their own access and usage permissions.
