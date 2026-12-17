# `symon-cuda-docs` — Local NVIDIA CUDA 13.5 & Reference Trees MCP Server

Zero-dependency, offline, read-only JSON-RPC 2.0 MCP `stdio` server built on Python stdlib + SQLite FTS5 BM25.

## Indexed Local Corpora
- **Official NVIDIA CUDA 13.5.0 HTML Manuals** (`SYMON_CUDA_DOCS_DIR`, default `~/cuda-13.5.0-docs/docs.nvidia.com/cuda/archive/13.5.0`): Blackwell Tuning Guide, CUDA Programming Guide, PTX ISA 9.5, Runtime/Driver/Math APIs, cuBLAS, Best Practices, and all remaining CUDA Toolkit manuals split into heading-anchored sections.
- **Pinned Upstream NVIDIA Reference Trees** (`SYMON_NVIDIA_REFS_DIR`, default `~/nvidia-refs`): `cutlass`, `cccl`, `cuda-samples`, `TransformerEngine`, `bitsandbytes`, and `dynamo` governed by `_pins/*.pin.json`.
- **Out-of-Tree FTS5 Index** (`SYMON_CUDA_DOCS_INDEX`, default `~/.cache/symon/cuda-docs-fts5.sqlite`, `0600`, SQLite WAL, never committed to Git).

## Read-Only Tool Surface
| Tool | Purpose |
| :--- | :--- |
| `list_cuda_manuals` | List all indexed CUDA 13.5 manuals with page/chunk counts |
| `search_cuda_docs` | Sub-millisecond BM25 search over CUDA 13.5 & PTX 9.5 sections (exact C++/PTX symbol support) |
| `get_cuda_doc` | Fetch full cleaned section text by `chunk_id` with optional adjacent context (`0..2`) |
| `list_nvidia_refs` | List pinned NVIDIA reference trees, commit SHAs, and declared licenses |
| `search_nvidia_refs` | Bounded read-only source search confined to a pinned NVIDIA reference tree |
| `read_nvidia_ref_file` | Bounded line-range reader (max 250 lines) with strict `realpath` containment |

## CLI Indexer & Registration

```bash
# Build or refresh the local SQLite FTS5 index
python3 bridges/mcp-outputs/symon-cuda-docs/indexer.py --rebuild

# Quick CLI search check
python3 bridges/mcp-outputs/symon-cuda-docs/indexer.py --search "ld.global.nc"

# Register with Antigravity (agy)
agy mcp add symon-cuda-docs /home/google/SymonStack/bridges/mcp-outputs/symon-cuda-docs/run_mcp_stdio.sh
```
