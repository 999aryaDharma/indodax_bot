"""A host that only RUNS models must not need the training stack (scikit-learn, scipy, torch)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[4] / "src"
PROBE = """
import sys
sys.path.insert(0, {src!r})
class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in {{'sklearn', 'scipy', 'torch', 'onnx', 'xgboost', 'onnxruntime', 'pyarrow'}}:
            raise ImportError('BLOCKED:' + name)
sys.meta_path.insert(0, Blocker())
import indodax_lab.models.registry as registry
from indodax_lab.runtime.model_sandbox import IsolationPolicy
"""


def test_the_registry_and_sandbox_import_without_the_training_libraries() -> None:
    code = PROBE.format(src=str(SRC))
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-800:]


def test_trainer_exports_still_resolve_lazily_where_the_training_stack_exists() -> None:
    from indodax_lab.models import M01Config, PortableBundle

    assert M01Config.__name__ == "M01Config" and PortableBundle.__name__ == "PortableBundle"


def test_m01_and_tree_bundles_load_and_predict_without_the_training_libraries(tmp_path: Path) -> None:
    import numpy as np
    import pandas as pd
    from sklearn.ensemble import IsolationForest

    from indodax_lab.models.artifacts import PortableBundle
    from indodax_lab.models.m01_logistic import M01Config, M01LogisticTrainer
    from indodax_lab.models.tree_export import export_isolation_forest

    names = ["f_a", "f_b", "f_c"]
    rng = np.random.default_rng(1)
    x = pd.DataFrame(rng.standard_normal((300, 3)), columns=names)
    y = pd.Series([i % 2 for i in range(300)])
    trainer = M01LogisticTrainer(config=M01Config(model_id="M01_t", version="1.0.0", max_iter=50, seed=1))
    fitted = trainer.train_and_calibrate(
        X_train=x.iloc[:240], y_train=y.iloc[:240], X_val=x.iloc[240:], y_val=y.iloc[240:], feature_names=names
    )
    (tmp_path / "m01.json").write_bytes(PortableBundle.from_m01(bundle=fitted, trainer=trainer).to_bytes())
    forest = IsolationForest(n_estimators=10, random_state=1).fit(x.to_numpy())
    (tmp_path / "m06.json").write_bytes(
        export_isolation_forest(
            forest, threshold=0.5, model_id="M06_t", version="1.0.0", feature_names=names,
            feature_set="tabular_bar_v1", parity_rows=x.to_numpy()[:4].tolist(), provenance={},
        )
    )
    code = PROBE.format(src=str(SRC)) + f"""
import pandas as pd
from indodax_lab.models.artifacts import PortableBundleLoader
from indodax_lab.models.tree_bundle import TreeEnsembleLoader
frame = pd.DataFrame([[0.1, 0.2, 0.3]], columns={names!r})
m01 = PortableBundleLoader().load_from_bytes(open({str(tmp_path / 'm01.json')!r}, 'rb').read())
m06 = TreeEnsembleLoader().load_from_bytes(open({str(tmp_path / 'm06.json')!r}, 'rb').read())
assert len(m01.predict_proba(frame)) == 1 and len(m06.predict_proba(frame)) == 1
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-1200:]


def test_every_name_a_lazy_package_advertises_resolves() -> None:
    import importlib

    for package in ("indodax_lab.models", "indodax_lab.models.dl", "indodax_lab.runtime"):
        module = importlib.import_module(package)
        missing = []
        for name in module.__all__:
            try:
                getattr(module, name)
            except Exception as exc:  # noqa: BLE001
                missing.append(f"{name}: {type(exc).__name__}")
        assert missing == [], f"{package}: {missing}"
