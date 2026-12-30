# English Switch title seeds

Source: [Xenon-Hacks/XORnado, seeds folder, v1.0.1](https://github.com/Xenon-Hacks/XORnado/tree/2676313a10a7c02af2e71bee87a5ba235e0803ee/seeds). The [MIT license](LICENSE) in this directory applies to these title data. This directory contains no XORnado application code or TID matrix.

Use `python tools/import_title_seeds.py PATH_TO_SEEDS_DIRECTORY` on the pinned source directory to reproduce the two text files, the second-button CSV and the license notice. Verify the hashes in `title_seeds.py` before updating.

Each text file lists the source columns first. A line beginning with @ introduces one title appearance and press type. Each following line contains the source time in sixteenths of a GBA frame and fourteen four-character hexadecimal fields. Four hyphens indicate an empty measurement. The zero-based position is the source index. Later title tables are sparse, so do not extrapolate from these positions. The second-button CSV retains the source descriptions.

Only the first FireRed title with Mono, Help and a calibrated first-title anchor is used to predict local Switch input. Alternative title passes, other settings and extra B presses are exposed for research, without controller actions.
