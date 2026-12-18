# Publication tables and figures

| Folder | Content |
|---|---|
| `tables/` | Final tables T01–T21 (CSV, and all together in `FINAL_MANUSCRIPT_READY_TABLES.xlsx`). `TABLE_SOURCES.csv` gives the repository source file of every table. Values are rounded for presentation; full-precision values are in the source files. |
| `figures/` | Final figures F1–F5 (PNG and LZW-compressed TIFF, 600 dpi) |
| `figure_source_data/` | The data plotted in every figure |

**Economic convention.** All economic quantities use the final I1 convention unless a column or file name states otherwise
(`ORIGINAL`, `I2`, `W1`, ...).

**Regeneration.** `python scripts/reproduce.py figures` regenerates the numerical figures from repository data. This includes the
content of manuscript Figs. 5–9 and supplementary Figs. S1–S3, S6 and S7. The output goes to `verification_output/figures/`. The
manuscript artwork was prepared separately from the same data and is not byte-identical to these renderings.

`documentation/REPRODUCIBILITY_MANIFEST.md` maps each manuscript and supplementary item to these files.
