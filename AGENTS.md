# Working on HitRadar

Follow the [App-Guidance baseline](https://github.com/Flux76HQ/App-Guidance/blob/main/shared/guidelines/project-baseline.md)
and keep the [HitRadar specification](https://github.com/Flux76HQ/App-Guidance/blob/main/projects/hitradar/specs/first-release.md)
aligned with changes. Verify stable supported upstream tool versions when selecting a toolchain, and commit its pins and lockfile.

Work goes to `beta`. Only an owner-requested promotion from `beta` goes to `main`.
The owner configures `beta` as the GitHub default and makes `only-from-beta` required for `main`.
The repository uses PR-side version bumps: enable the local hook with `python scripts/setup_hooks.py`.
Write release notes in Dutch and English for each version bump in `docs/releases/vX.Y.Z.md`.
When cutting a beta prerelease, write the same two sections in `docs/releases/vX.Y.Z-beta.N.md`.

The update check follows [the App-Guidance release-check pattern](https://github.com/Flux76HQ/App-Guidance/blob/main/shared/guidelines/update-check.md).
`HITRADAR_UPDATE_CHECK=false` disables it. The popup cannot change the image or restart the container.

Performance work follows the [performance playbook](https://github.com/Flux76HQ/App-Guidance/blob/main/shared/guidelines/performance-playbook.md).
Measured data and the benchmark command live in `docs/performance.md`; query-plan and filter-semantic
guards live in `tests/test_database_performance.py`. The `database-performance` CI job enforces
the two-million-entry latency budgets. Preserve the original substring/filter semantics and
refresh read models in the same transaction as chart writes.
