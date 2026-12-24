# Open3DModeling

A self-hosted web workbench for going from a short part description to editable, printable CAD. The app serves its own frontend, REST API, and MCP endpoint from one container. The Helm chart can also deploy other components as separate releases; reverse proxy, TLS, and access control belong to your cluster.

## Try it

Enter a prompt or pick a built-in example:

| Prompt | What to check |
| --- | --- |
| `Build a drywall patch clip` | 12.7 mm default board thickness, backing tab with a screw hole, and two drywall references. Try `set clip width to 28 mm` as a follow-up. |
| `Make a cable clip for an 8 mm cable` | Open ring, mounting screw hole, and an 8 mm reference cable. |
| `Make a 40 mm wide right-angle mounting bracket` | Four through holes, two per leg. |

- **Editor:** Run a starter part with one click, edit its dimensions with sliders, or send a follow-up such as `set board thickness to 15.9 mm`. Custom plans use prompt revisions (with OpenRouter) or updated plans (from an MCP client), not sliders.
- **Try it:** Open the **physics sandbox** to test a fixed part against balls or pegs. For custom plans with vertical cylinder cuts, choose a hole target and a peg diameter; the mesh determines where it stops. With OpenRouter configured, **Generate test scene** creates and drops purpose-sized balls, pegs, or blocks for the current design. Rapier runs the collisions in the browser; the model only supplies a validated setup, never executable code. Guided drywall, cable, and bracket fits, geometry inspection, and the floor drop remain separate tools. These previews do not predict flex, stress, or load capacity.
- **Build it:** Preview the part on a print bed and download STEP, STL, or 3MF. The print files exclude fit references. Set the printer, orientation, and supports in your slicer and check fit on a physical test piece.

Choose **Metric (mm)** or **Imperial (in)** in the toolbar. This changes dimensions, editable values, fit measurements, and print-bed labels in your browser. The preference is saved locally. Prompts can use explicit units either way; API and CAD export units do not change.

Without a prompt-model key, the browser uses the three built-in recipes. To generate a different shape, enable OpenRouter below or use an MCP client. Custom plans are bounded to one connected solid built by adding or subtracting boxes and axis-aligned cylinders. The studio validates and exports the CAD itself; it never runs model-generated code. If your design needs separately moving joints (for example, a six-axis robot arm), design each printable component separately. The studio does not assemble or simulate articulated joints.

## Run locally

Requires Docker on Linux, macOS, or Windows in Linux container mode. From the repository root:

```sh
docker build -t open3dmodeling:local .
docker run --rm -p 127.0.0.1:8000:8000 -v open3d-data:/data open3dmodeling:local
```

Open <http://127.0.0.1:8000>. The named volume preserves model revisions across restarts. The image runs the UI and backend together; neither a CDN nor an external inference service is required. The published GitHub Actions image targets `linux/amd64`.

### Configure browser models

Give the server a dedicated `OPENROUTER_API_KEY`. For Docker, pass `-e OPENROUTER_API_KEY` from the environment, or supply it through your container secret manager. Without a key, the browser shows **Built-in prompts only**. Starter geometry, manual physics, and `build_cad_plan` over MCP still work.

| Environment variable | Purpose |
| --- | --- |
| `OPEN3D_DESIGN_MODEL` | Default for the **CAD designer** (free-form prompts and revisions). |
| `OPEN3D_SANDBOX_MODEL` | Default for the **fit planner** (**Generate test scene** in Try it). |
| `OPEN3D_PROMPT_MODEL` | Shared fallback for any unset role. Defaults to `anthropic/claude-sonnet-5.6`. |
| `OPEN3D_ALLOWED_MODELS` | Comma-separated additional OpenRouter model IDs to offer in both pickers. The two role defaults are also allowed. |

Use [OpenRouter models that support structured output](https://openrouter.ai/docs/guides/features/structured-outputs). For example, set `OPEN3D_DESIGN_MODEL=anthropic/claude-sonnet-5.6` and `OPEN3D_SANDBOX_MODEL=anthropic/claude-haiku-5.5` to use the cheaper model for test setups. Choosing **Deployment default** leaves the role under server configuration. The browser never receives the API key and cannot request arbitrary models.

When enabled, free-form prompts and the design being revised are sent to OpenRouter and its selected provider. **Generate test scene** makes a separate request only when you click it, sending the current design and an optional test goal. Starter buttons, dimension sliders, and the manual sandbox still work locally. For a first custom prompt, try `Make a 72 × 26 × 30 mm holder with three 12 mm vertical blind holes, leaving a 3 mm floor`. The app asks for clarification or reports an error instead of silently substituting a starter part.

## Install on Kubernetes

```sh
export OPEN3D_IMAGE=ghcr.io/dafrimer/open3dmodeling:main
helm upgrade --install studio ./charts/cad-studio -n cad --create-namespace \
  -f deploy/studio.values.yaml --set-string image.ref="$OPEN3D_IMAGE" --wait
kubectl -n cad port-forward svc/cad-studio 8000:8000
```

Use a digest or a commit tag instead of `:main` for reproducible deployments. You can also build and push the image to your own registry (set `imagePullSecrets` for a private image). `helm package ./charts/cad-studio` creates an importable chart; `helm template` with the same values renders plain manifests.

For shared use, point your **existing authenticated reverse proxy** at `cad-studio.cad.svc:8000`. Nothing is exposed publicly by the chart. The API and MCP trust authorized proxy users and do not provide per-user isolation; do not expose them to the public internet unauthenticated. The bundled values run one replica with an artifact PVC. Set `persistence.existingClaim` to preserve data independently of the release. Storage defaults to a maximum of 1,024 revisions (`OPEN3D_MAX_REVISIONS`); archive old revision directories during maintenance if you reach this limit.

Before enabling paid inference, put both the UI and `/mcp` behind authentication. Use a dedicated spend-capped key in a Kubernetes Secret and allow DNS and HTTPS egress to `openrouter.ai` through your cluster's egress policy. If you use Bitwarden and External Secrets Operator, sync a CAD-specific Bitwarden item to a Secret in the release namespace. Reference that Secret rather than placing the key in Helm values:

```yaml
# Additional chart values. The named Secret must already exist in the release namespace.
env:
  - name: OPENROUTER_API_KEY
    valueFrom:
      secretKeyRef:
        name: open3dmodeling-llm
        key: api-key
  - name: OPEN3D_DESIGN_MODEL
    value: anthropic/claude-sonnet-5.6
  - name: OPEN3D_SANDBOX_MODEL
    value: anthropic/claude-haiku-5.5
```

## Agent and developer interfaces

- **MCP**: Streamable HTTP at `/mcp`; `list_examples`, `generate_model(prompt, revision?)`, `update_parameters(revision, parameters)`, and `build_cad_plan(plan)`. The last tool lets a connected assistant create custom CAD with its own configured model without a studio API key. Open the result in the viewer at `/?revision=<revision>` on the same host.
- **OpenCode client:** Run `opencode mcp add open3dmodeling --url http://127.0.0.1:8000/mcp` from its project (replace the base URL with your studio's URL). `opencode mcp list` should show it connected. Ask OpenCode to use `build_cad_plan` and return a viewer link. Use its normal MCP authentication setup if the proxy requires it.
- **REST**: `/docs` for OpenAPI; `GET /api/models` lists the deployment's approved models and role defaults (filter by model publisher, e.g. `?provider=anthropic`). `POST /api/design` and `POST /api/design/{revision}/sandbox` accept an optional approved `model` to override that role's default. Sandbox generation does not save or modify the design. Dimensions use millimeters; GLB uses glTF meters.
- **Development**: Python 3.12, `libgl1`, `libglib2.0-0` (or its t64 equivalent), and Node.js 22. Install with `pip install -r requirements.txt` and `npm ci --prefix web`, then run `npm run build --prefix web` and `uvicorn app.server:app`. No running Kubernetes is required.
- **Checks**: `pip install pytest==8.4.2` and `python -m pytest -q tests/test_studio.py`; `npm run build --prefix web`; `helm lint --strict charts/cad-studio -f deploy/studio.values.yaml --set-string image.ref=open3dmodeling:local`. To exercise a built image, run `IMAGE=open3dmodeling:local bash tests/container-smoke.sh`.

Project source is [MIT-licensed](LICENSE); bundled dependencies keep their respective licenses.
