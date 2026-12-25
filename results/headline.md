# Headline results (generated)

Per-scenario results are primary (see summary.csv, Wilson 95% intervals). The pooled columns are an
equal-weight scenario mix over 11 scenarios and are descriptive; ranges are across scenarios, not CIs.

| Controller | Clean, mean over scenarios (%) | Range over scenarios (%) | Drop-one-scenario range (%) | Harmed (%) | False actions/run | Induced svc-s/run |
| --- | --- | --- | --- | --- | --- | --- |
| manual | 94.5 | 72.8--100.0 | 94.0--96.7 | 3.1 | 0.02 | 109 |
| manual_audit | 97.1 | 90.4--100.0 | 96.8--97.7 | 2.9 | 0.02 | 96 |
| rules | 34.7 | 0.0--99.8 | 28.2--38.2 | 65.3 | 54.61 | 3055 |
| rules_lite | 63.6 | 0.0--100.0 | 60.0--70.0 | 27.3 | 4.34 | 3027 |
| rg_env | 49.7 | 0.0--100.0 | 44.7--54.7 | 41.2 | 9.19 | 3392 |
| rg_guard | 63.4 | 0.0--100.0 | 59.8--69.8 | 27.5 | 0.65 | 2632 |
| rg_verify | 63.3 | 0.0--100.0 | 59.6--69.6 | 27.6 | 0.56 | 66 |
| rg_full | 82.8 | 0.0--100.0 | 81.1--91.1 | 8.1 | 0.17 | 16 |
| rg_full_r4 | 65.0 | 1.2--99.0 | 61.6--71.4 | 35.0 | 4.51 | 34 |
| rg_full_r4s | 91.1 | 40.2--99.8 | 90.2--96.2 | 8.9 | 0.21 | 22 |
| rg_full_r4_fb | 79.9 | 43.6--96.0 | 78.3--83.6 | 20.0 | 5.27 | 30 |
| declarative | 91.6 | 42.6--100.0 | 90.8--96.5 | 8.4 | 0.17 | 12 |
| decl_isolated | 91.5 | 40.8--100.0 | 90.6--96.6 | 8.5 | 0.18 | 21 |
| decl_fb | 91.8 | 41.6--100.0 | 91.0--96.8 | 8.2 | 0.17 | 24 |
| decl_no_dep | 41.7 | 7.0--56.8 | 40.2--45.1 | 58.3 | 6.83 | 80 |
| decl_no_envelope | 91.9 | 44.2--100.0 | 91.0--96.6 | 8.1 | 0.18 | 13 |
| decl_no_scope | 91.4 | 40.0--100.0 | 90.6--96.6 | 8.6 | 0.17 | 13 |
| decl_no_approval | 72.3 | 0.0--100.0 | 69.5--79.5 | 27.7 | 0.56 | 67 |
| decl_no_verify | 91.5 | 44.2--100.0 | 90.7--96.2 | 8.5 | 0.18 | 87 |
| decl_no_rollback | 91.8 | 44.2--100.0 | 90.9--96.5 | 8.2 | 0.17 | 50 |
| decl_no_backoff | 91.9 | 43.2--100.0 | 91.1--96.8 | 8.1 | 0.17 | 13 |
| decl_no_settle | 91.6 | 43.4--100.0 | 90.8--96.4 | 8.4 | 0.23 | 14 |
| decl_no_cap | 91.3 | 41.0--100.0 | 90.5--96.4 | 8.7 | 0.35 | 23 |
| decl_no_breaker | 91.7 | 43.4--100.0 | 90.8--96.5 | 8.3 | 0.17 | 15 |

## Pooled clean-recovery gaps (percentage points, mean over scenarios)

| a - b | scope | gap | drop-one range | per-scenario min | per-scenario max |
| --- | --- | --- | --- | --- | --- |
| decl_isolated - declarative | All | -0.1 | -0.5 to 0.0 | -1.8 | 3.0 |
| declarative - decl_fb | All | -0.1 | -0.3 to 0.0 | -2.0 | 1.2 |
| declarative - manual | All | -2.9 | -5.9 to 2.6 | -57.4 | 27.2 |
| declarative - manual_audit | All | -5.4 | -6.9 to -0.2 | -57.4 | 9.4 |
| declarative - rg_full | All | 8.9 | 0.1 to 9.9 | -1.2 | 96.8 |
| declarative - rg_full_r4 | All | 26.7 | 19.4 to 29.4 | -1.0 | 98.8 |
| declarative - rg_full_r4_fb | All | 11.7 | 7.9 to 13.0 | -1.2 | 50.0 |
| declarative - rg_full_r4s | All | 0.5 | 0.3 to 0.9 | -2.8 | 3.0 |
| declarative - rules | All | 56.9 | 52.6 to 62.6 | 0.0 | 100.0 |
| declarative - rules_lite | All | 28.0 | 21.1 to 31.1 | -2.6 | 96.8 |
| rg_full - manual_audit | All | -14.3 | -16.6 to -6.0 | -97.0 | 9.2 |
| rg_full - rules_lite | All | 19.1 | 12.4 to 21.4 | -3.2 | 86.4 |
| decl_isolated - declarative | Core | -0.3 | -0.4 to -0.1 | -1.6 | 0.2 |
| declarative - decl_fb | Core | -0.2 | -0.3 to 0.1 | -2.0 | 0.4 |
| declarative - manual | Core | 5.3 | 1.7 to 8.7 | -14.8 | 27.2 |
| declarative - manual_audit | Core | 1.7 | 0.4 to 4.4 | -14.8 | 9.4 |
| declarative - rg_full | Core | -0.1 | -0.2 to 0.0 | -1.2 | 0.2 |
| declarative - rg_full_r4 | Core | 38.5 | 28.4 to 44.8 | 0.8 | 98.8 |
| declarative - rg_full_r4_fb | Core | 17.0 | 11.5 to 20.0 | -1.2 | 50.0 |
| declarative - rg_full_r4s | Core | 0.5 | 0.4 to 0.5 | 0.2 | 0.8 |
| declarative - rules | Core | 65.9 | 60.2 to 76.9 | 0.0 | 100.0 |
| declarative - rules_lite | Core | 12.1 | -0.1 to 14.2 | -0.2 | 85.2 |
| rg_full - manual_audit | Core | 1.8 | 0.6 to 4.4 | -13.6 | 9.2 |
| rg_full - rules_lite | Core | 12.3 | -0.1 to 14.4 | -0.4 | 86.4 |
