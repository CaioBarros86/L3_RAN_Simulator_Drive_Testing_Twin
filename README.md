# L3 RAN Simulator

Synthetic drive-testing twin for reproducible LTE mobility, radio and service
scenarios. It generates an observed drive-test view and a separate ground-truth
view so diagnostics can be evaluated without exposing production data.

> Canonical public candidate: v1.8, validated-plausibility edition.

## Demonstrated capabilities

- COST-231 Hata propagation with antenna pattern and correlated shadowing.
- A1, A2, A3 and A4 event logic.
- RRC state, handover interruption and re-establishment behavior.
- VoLTE and FTP service-state dynamics.
- Deterministic fault planning with a fixed random seed.
- Baseline-versus-fault comparison.
- Artifact manifests, SHA-256 hashes and independent package validation.

```mermaid
flowchart LR
    A["Synthetic route + RAN"] --> B["Radio environment"]
    B --> C["Mobility state machine"]
    C --> D["Service and fault states"]
    D --> E["Observed trace"]
    D --> F["Ground truth"]
```

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m pytest
python -m l3_ran_simulator \
  --route examples/route_example.csv \
  --ran examples/ran_example.csv \
  --config config_example.yaml \
  --out-dir simulation_output
```

Windows activation: `.venv\Scripts\activate`.

The example coordinates and identifiers are deliberately synthetic.

## Output integrity

A successful run produces a versioned folder and ZIP containing:

- observed drive-test CSV;
- baseline and scenario ground truth;
- fault plan and manifest;
- scenario comparison;
- run summary;
- artifact manifest;
- `SUCCESS.marker`.

Validate a result package with:

```bash
python validate_result_package.py path/to/result.zip
```

## Scope boundary

This is a simulation and educational validation tool. It is not a calibrated
replacement for RF planning software, field measurements or vendor conformance
testing. TTT is intentionally outside the current public model.

MIT licensed. See [SECURITY.md](SECURITY.md).
