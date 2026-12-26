# Keliling UB — Project Agent Instructions

For any game-development task, load the `router` skill first and follow the skill it points to.

## Staged Approval Workflow (Mandatory)
This project progresses strictly step by step. Always **stop and request user ACC** before moving to the next phase:
- **Tahap 1:** Skill installation, project setup, real-world UB OSM data, and GDD (`docs/GDD.md`).
- **Tahap 2:** 3D Campus Map Design in Blender 5.3 (`blender/`), real-world scale, UB almamater student, Sepeda, **BEAM UB (Beam Rover)**, Motor & renders -> `.glb` export.
- **Tahap 3:** Three.js static web game (`web/`) with third-person UB student (almamater) + jalan kaki, sepeda, BEAM UB (Beam Rover), dan motor.
- **Tahap 4:** Browser playtest, optimization, and final static build (`web/dist/`).

## Git Workflow
- Commit and push incrementally to GitHub (`mhattaprima/keliling-ub`) at each meaningful milestone/module completion.

## World & Coordinate Conventions
- **Location:** Kampus I Universitas Brawijaya, Jl. Veteran, Malang, East Java, Indonesia.
- **Scale:** `1 unit = 1 meter` (real-world 1:1).
- **Local Metric Origin:** Lapangan Rektorat / Bundaran UB (`lat = -7.9525, lon = 112.6138`).
  - **Three.js (+Y up):** `localX = +East (m)`, `localY = +Up (m)`, `localZ = +South (m)`.
  - **Blender (+Z up):** `x = +East (m)`, `y = +North (m)` (`y = -localZ`), `z = +Up (m)`.
- **Visual Direction:** Architectural Clean & Realistic (PBR materials, faithful UB building colors & proportions).

## Asset Pipeline
- Source models: `blender/keliling-ub.blend` and generator scripts in `blender/scripts/`.
- Preview renders: `blender/renders/`.
- Web-ready exports: `blender/exports/*.glb` (compressed for static web delivery, target total `< 25 MB`).
- Static website: `web/` (outputs to `web/dist/` with zero backend required).
