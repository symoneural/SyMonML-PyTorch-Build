# Mounted Google Drive (`/home/google/gdrive`) Deduplication & Compression Scanner

Python toolkit for indexing `/home/google/gdrive`, scanning compressed archive manifests (`.zip`, `.7z`, `.iso`, `.tar`, `.tar.gz`/`.tgz`, `.tar.bz2`, `.tar.xz`, `.tar.zst`, `.gz`), and finding duplicate files, cloned folders, heavily overlapping folders, duplicate archives, and archives already extracted onto Drive.

## Disk & Transfer Safety
Because `/home` has limited free space compared to a 3.9+ TiB Google Drive mount (`--vfs-cache-mode=full`), these scripts avoid filling the VFS cache:
- `scan_gdrive_index.py` uses `--engine hybrid` by default (verifies `/home/google/gdrive` and indexes Drive metadata + MD5 checksums via `rclone lsjson -R --fast-list --hash` with zero payload downloads), or `--engine mount` for pure parallel `os.scandir` + sparse head/tail hashing on size collisions.
- `scan_compressions.py` reads seekable Central Directories / headers directly on `/home/google/gdrive` for `.zip`, `.7z`, `.iso`, and `.gz`, streams small/medium tarballs directly on `/home/google/gdrive`, and streams larger `.tar.*` files via `rclone cat` in memory without writing multi-GB cache files to NVMe. Every step enforces a `>= 18 GiB` free disk guard on `/home/google`.

## Usage

```bash
# Run everything end-to-end:
python3 -u /home/google/SymonStack/scripts/gdrive_dedup/run_all.py

# Or run individual phases:
python3 -u /home/google/SymonStack/scripts/gdrive_dedup/scan_gdrive_index.py
python3 -u /home/google/SymonStack/scripts/gdrive_dedup/scan_compressions.py
python3 -u /home/google/SymonStack/scripts/gdrive_dedup/analyze_duplicates.py
python3 -u /home/google/SymonStack/scripts/gdrive_dedup/export_csv_reports.py
```

Outputs are written to `/home/google/SymonStack/scripts/gdrive_dedup/output/`:
- `gdrive_index.sqlite` — complete SQLite index of files, folders, tree hashes, and scanned archive entries
- `DEDUPLICATION_REPORT.md` — prioritized human-readable report
- `duplicates_summary.json` — machine-readable JSON results
- `csv/` — full untruncated CSV tables (`exact_duplicate_files.csv`, `compressed_archives.csv`, `exact_cloned_folders.csv`, `near_duplicate_folders.csv`, `archives_already_extracted.csv`, `overlapping_archives.csv`)
