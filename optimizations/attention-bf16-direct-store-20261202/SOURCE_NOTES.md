# Source snapshot notes

These files are byte-identical snapshots of the tested experimental sources, not a ready-to-install replacement for the repository compatibility layer.

- `source/kernel/`: original finite-FP32 to BF16 TIK builder, runtime base and queue adapter.
- `source/repairs/gil-release/`: tested C++ GIL-release binding and isolated extension loader.
- `source/original-bridge/queued_store.cpp`: original bridge, for reviewing the one-line binding change; do not substitute it for the repair.
- `source/overlay/`: tested DiT-scoped output integration and model hooks. They retain original experiment-tree import relationships, environment variables and shape guards.

The original import tree is recorded in SOURCE_MANIFEST.json. In particular, the repaired queued_store module must be imported before the output overlay so that attention_adapter and prob_direct_output use the repaired bridge. The kernel constructor inherits the original DirectStore runtime. The tested model hooks use the successful baseline compatibility layer and original checks.

This publication does not install the snapshot, rewrite the root deployment launchers, or provide missing experiment-tree dependencies automatically. Compiled kernels/extensions, weights, full profiles, raw logs and media remain in the local archive. Follow the reports for scope and limitations; do not run these fragments as an independently validated deployment package.
