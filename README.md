# Open3DModeling

A self-hosted web workbench for going from a short part description to editable, printable CAD. The app serves its own frontend, REST API, and MCP endpoint from one container. The Helm chart can also deploy other components as separate releases; reverse proxy, TLS, and access control belong to your cluster.

## Try it

Enter a prompt or pick a built-in example:

| Prompt | What to check |
| --- | --- |
| `Build a drywall patch clip` | 12.7 mm default board thickness, backing tab with a screw hole, and two drywall references. Try `set clip width to 28 mm` as a follow-up. |
| `Make a cable clip for an 8 mm cable` | Open ring, mounting screw hole, and an 8 mm reference cable. |
| `Make a 40 mm wide right-angle mounting bracket` | Four through holes, two per leg. |

**Editor**: orbit and inspect the model; change dimensions with the sliders or send a follow-up such as `set board thickness to 15.9 mm`. **Try it**: section the model, separate and hide fit references, or drag and drop the part in a rigid-body preview. The drop uses an approximate collision shape and does not test flex, loads, or material strength. **Build it**: preview the part against a print bed, check the footprint, and download STEP, STL, or 3MF. The exports exclude fit references; set the actual printer and slicing options in your slicer. Verify fit and suitability on a physical test piece before use.

The prototype recognizes the three part families above and runs without any model subscription or API key. It is not a general-purpose LLM or Python execution service. To use it from an assistant, connect its MCP client; no particular provider or model is required. Prompts and MCP calls use the same validated dimensions and immutable revision store. New families belong in `app/designs.py` and `app/geometry.py`.

## Run locally

Requires Docker on Linux, macOS, or Windows in Linux container mode. From the repository root:

```sh
docker build -t open3dmodeling:local .
docker run --rm -p 127.0.0.1:8000:8000 -v open3d-data:/data open3dmodeling:local
```

Open <http://127.0.0.1:8000>. The named volume preserves model revisions across restarts. The image runs the UI and backend together; neither a CDN nor an external inference service is required. The published GitHub Actions image targets `linux/amd64`.

## Install on Kubernetes

```sh
export OPEN3D_IMAGE=ghcr.io/dafrimer/open3dmodeling:main
helm upgrade --install studio ./charts/cad-studio -n cad --create-namespace \
  -f deploy/studio.values.yaml --set-string image.ref="$OPEN3D_IMAGE" --wait
kubectl -n cad port-forward svc/cad-studio 8000:8000
```

Use a digest or a commit tag instead of `:main` for reproducible deployments. You can also build and push the image to your own registry (set `imagePullSecrets` for a private image). `helm package ./charts/cad-studio` creates an importable chart; `helm template` with the same values renders plain manifests.

For shared use, point your **existing authenticated reverse proxy** at `cad-studio.cad.svc:8000`. Nothing is exposed publicly by the chart. The API and MCP trust authorized proxy users and do not provide per-user isolation; do not expose them to the public internet unauthenticated. The bundled values run one replica with an artifact PVC. Set `persistence.existingClaim` to preserve data independently of the release. Storage defaults to a maximum of 1,024 revisions (`OPEN3D_MAX_REVISIONS`); archive old revision directories during maintenance if you reach this limit.

## Agent and developer interfaces

- **MCP**: Streamable HTTP at `/mcp`; `list_examples`, `generate_model(prompt, revision?)`, `update_parameters(revision, parameters)`.
- **REST**: `/docs` for OpenAPI; `/api/examples`, `/api/design`, and immutable revision URLs for downloads. Dimensions use millimeters, GLB uses glTF meters.
- **Development**: Python 3.12, `libgl1`, `libglib2.0-0` (or its t64 equivalent), and Node.js 22. Install with `pip install -r requirements.txt` and `npm ci --prefix web`, then run `npm run build --prefix web` and `uvicorn app.server:app`. No running Kubernetes is required.
- **Checks**: `pip install pytest==8.4.2` and `python -m pytest -q tests/test_studio.py`; `npm run build --prefix web`; `helm lint --strict charts/cad-studio -f deploy/studio.values.yaml --set-string image.ref=open3dmodeling:local`. To exercise a built image, run `IMAGE=open3dmodeling:local bash tests/container-smoke.sh`.

Project source is [MIT-licensed](LICENSE); bundled dependencies keep their respective licenses.
