# Environment reconstruction

The archived full run used Windows and Python 3.10.21. `conda_explicit.txt` is the historical Windows conda inventory; it may omit pip-installed packages and is not cross-platform. `requirements-core.txt` lists the recorded versions of directly imported scientific packages, not a fully resolved transitive lock file. The exact original pip freeze is omitted because its local build URLs are not a portable installer.

Try a fresh environment (Anaconda Prompt):

```bat
conda create -n sofc_repro python=3.10 pip git -y
conda activate sofc_repro
python -m pip install -r environment/requirements-core.txt
python tools/install_omr.py
python tools/check_environment.py
```

The pinned versions are historical; availability and compatibility of the fresh installation must be tested on the target platform. Do not silently substitute versions. If a pin cannot be resolved, use the existing historical environment or document the dependency change and compare results. For the archived Windows conda packages, `conda create -n sofc_repro --file environment/conda_explicit.txt` is an alternative starting point, followed by the missing pip packages. The original OMR file is not redistributed; the helper retrieves the pinned public upstream source and checks the original byte hash before saving it locally.
