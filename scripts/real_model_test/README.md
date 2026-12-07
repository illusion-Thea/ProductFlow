# Standalone real-model test worker

The standalone test run contains machine-specific files such as `private.json`,
`manifest.json`, database credentials, PIDs, logs, storage, and the approved
runtime snapshot. Those files stay under `.local/` and must not be committed.

The reusable worker and installer are tracked here. After creating a standalone
test run on another machine, install the repository-owned worker with:

```powershell
python scripts/real_model_test/install_workflow_worker.py `
  --root D:\Code\ProductFlow\.local\real-model-test\20261204
```

The installer only updates that run's `manage.py` and `upgrade.py`. The next
`manage.py start` includes `workflow_worker`, while the actual worker code is
loaded from this tracked repository path. It does not alter secrets, manifest
process records, database contents, storage, or the read-only runtime snapshot.
