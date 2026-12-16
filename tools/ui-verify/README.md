# UI walkthrough verifier

Checks every step in `docs/walkthroughs.yaml` that has a URL in a real browser (Playwright), read-only:
it signs in, opens the page, looks for the step's `check` strings and saves a screenshot.

```bash
cd tools/ui-verify
npm install && npx playwright install chromium
node verify.mjs              # all labs
node verify.mjs uc4 uc13     # selected labs
node verify.mjs --discover   # dump the dashboard/console menus (results/ui-nav.json)
```

- Login: create `<repo>/.env.ui-login` with `UI_USER=` and `UI_PASSWORD=` (git-ignored; never printed).
  The script signs in through OpenShift OAuth / Keycloak (`rhbk`), the Jaeger oauth-proxy, and Grafana's
  local admin (password from `labs/day04-eval-cost-obs/grafana/02-grafana.yaml`, or `GRAFANA_PASSWORD`).
- Outputs (git-ignored): `docs/walkthrough-shots/<uc>-<n>.png`, `results/ui-verify.json`.
- Don't wrap it in `timeout`: GNU timeout runs the child in its own process group and the browser
  gets terminated after login.
- After editing the YAML: `python3 tools/render_walkthroughs.py` (READMEs) and
  `python3 tools/build_lab_guide.py` (run sheet).
