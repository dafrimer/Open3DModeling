import {
  Box3, DirectionalLight, GridHelper, Group, HemisphereLight, Material, Mesh,
  MeshStandardMaterial, NeutralToneMapping, Object3D, PerspectiveCamera, Plane, PropertyBinding,
  Scene, Texture, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { artifactUrl } from './api';
import type { Design } from './api';

export interface PreviewOptions {
  section: number;
  exploded: boolean;
  hideReferences: boolean;
}

interface ModelPart {
  group: Group;
  reference: boolean;
  named: boolean;
  bounds: Box3;
}

interface Model {
  root: Group;
  parts: ModelPart[];
  materials: Set<Material>;
}

const defaultView = new Vector3(1.3, 0.92, 1.45).normalize();
const fullPreview: PreviewOptions = { section: 100, exploded: false, hideReferences: false };

function release(root: Object3D): void {
  const geometries = new Set<Mesh['geometry']>();
  const materials = new Set<Material>();
  const textures = new Set<Texture>();
  root.traverse((object) => {
    if (!(object instanceof Mesh)) return;
    geometries.add(object.geometry);
    for (const material of Array.isArray(object.material) ? object.material : [object.material]) {
      materials.add(material);
    }
  });
  for (const geometry of geometries) geometry.dispose();
  for (const material of materials) {
    for (const value of Object.values(material)) {
      if (value instanceof Texture) textures.add(value);
    }
    material.dispose();
  }
  for (const texture of textures) texture.dispose();
}

export class CadViewer {
  private readonly scene = new Scene();
  private readonly camera = new PerspectiveCamera(38, 1, 0.005, 75);
  private readonly renderer: WebGLRenderer;
  private readonly controls: OrbitControls;
  private readonly loader = new GLTFLoader();
  private readonly clip = new Plane(new Vector3(0, -1, 0));
  private readonly clippingPlanes = [this.clip];
  private readonly previewBounds = new Box3();
  private model: Model | undefined;
  private fetchModel: AbortController | undefined;
  private options = fullPreview;
  private viewportAspect = 1;
  private frameQueued = false;

  constructor(private readonly host: HTMLElement) {
    this.renderer = new WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.toneMapping = NeutralToneMapping;
    this.renderer.localClippingEnabled = true;
    const canvas = this.renderer.domElement;
    canvas.tabIndex = 0;
    canvas.setAttribute('aria-label', 'Interactive CAD viewport. Drag to orbit, scroll to zoom, or use the arrow keys to pan.');
    host.append(canvas);

    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.18;
    this.controls.minDistance = 0.18;
    this.controls.maxDistance = 20;
    this.controls.listenToKeyEvents(canvas);
    this.controls.addEventListener('change', this.render);

    const minorGrid = new GridHelper(14, 140, 0xd4dbe8, 0xe7ebf3);
    const majorGrid = new GridHelper(14, 28, 0xcbd4e4, 0xdbe2ee);
    minorGrid.position.y = -0.003;
    majorGrid.position.y = -0.002;
    this.scene.add(minorGrid, majorGrid, new HemisphereLight(0xffffff, 0x9ca6c4, 2.1));
    const key = new DirectionalLight(0xfff8ef, 2.5);
    const fill = new DirectionalLight(0xdce9ff, 1.2);
    key.position.set(3, 6, 4);
    fill.position.set(-4, 3, -4);
    this.scene.add(key, fill);

    new ResizeObserver(this.resize).observe(host);
    this.resize();
    this.reset();
  }

  private render = (): void => {
    if (this.frameQueued) return;
    this.frameQueued = true;
    requestAnimationFrame(() => {
      this.frameQueued = false;
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    });
  };

  private resize = (): void => {
    const { clientWidth: width, clientHeight: height } = this.host;
    if (!width || !height) return;
    const inset = Math.min(width * 0.5,
      Number.parseFloat(getComputedStyle(this.host).getPropertyValue('--inspector-inset')) || 0);
    const previousAspect = this.viewportAspect;
    this.viewportAspect = (width - inset) / height;
    this.camera.setViewOffset(width, height, inset / 2, 0, width, height);
    this.renderer.setSize(width, height, false);
    if (this.viewportAspect < Math.min(1, previousAspect)) {
      this.zoom(Math.min(1, previousAspect) / this.viewportAspect);
    }
    this.render();
  };

  reset(): void {
    let distance = 2.75;
    if (this.previewBounds.isEmpty()) {
      this.controls.target.set(0, 0.15, 0);
    } else {
      this.previewBounds.getCenter(this.controls.target);
      const radius = this.previewBounds.getSize(new Vector3()).length() / 2;
      const halfFov = this.camera.fov * Math.PI / 360;
      const fitFov = Math.atan(Math.tan(halfFov) * Math.min(this.viewportAspect, 1));
      distance = radius * 1.13 / Math.sin(fitFov);
    }
    this.camera.position.copy(this.controls.target).addScaledVector(defaultView, distance);
    this.controls.update();
    this.render();
  }

  zoom(factor: number): void {
    this.camera.position.sub(this.controls.target).multiplyScalar(factor).add(this.controls.target);
    this.controls.update();
    this.render();
  }

  private clear(): void {
    if (!this.model) return;
    this.scene.remove(this.model.root);
    release(this.model.root);
    this.model = undefined;
    this.previewBounds.makeEmpty();
    this.render();
  }

  async show(design: Design, resetView: boolean): Promise<void> {
    this.fetchModel?.abort();
    const controller = new AbortController();
    this.fetchModel = controller;
    const { signal } = controller;
    try {
      const url = artifactUrl(design.files.glb);
      const response = await fetch(url, { signal });
      if (!response.ok) throw new Error(`The preview file could not be loaded (HTTP ${response.status}).`);
      const gltf = await this.loader.parseAsync(await response.arrayBuffer(), new URL('.', url).href);
      if (signal.aborted) {
        release(gltf.scene);
        return;
      }

      const root = new Group();
      const groups = new Map<number, ModelPart>();
      const names = new Map<string, number>();
      const sanitizedNames = new Map<string, number | null>();
      design.parts.forEach(({ name }, index) => {
        names.set(name, index);
        const sanitized = PropertyBinding.sanitizeNodeName(name);
        sanitizedNames.set(sanitized, sanitizedNames.has(sanitized) ? null : index);
      });
      const meshes: Array<{ mesh: Mesh; index: number }> = [];
      const visit = (node: Object3D, inherited: number): void => {
        const name = typeof node.userData.name === 'string' ? node.userData.name : node.name;
        const index = names.get(name) ?? sanitizedNames.get(name) ?? inherited;
        if (node instanceof Mesh) meshes.push({ mesh: node, index });
        for (const child of node.children) visit(child, index);
      };
      gltf.scene.updateMatrixWorld(true);
      visit(gltf.scene, -1);

      const materials = new Set<Material>();
      const fallbacks = new Map<Material, Map<boolean, MeshStandardMaterial>>();
      const asPartMaterial = (material: Material, reference: boolean): Material => {
        if (material instanceof MeshStandardMaterial && !material.vertexColors
            && gltf.parser.associations.get(material)?.materials === undefined) {
          let colors = fallbacks.get(material);
          if (!colors) fallbacks.set(material, colors = new Map());
          let fallback = colors.get(reference);
          if (!fallback) {
            fallback = material.clone();
            fallback.color.setHex(reference ? 0x929eae : 0x36467c);
            fallback.metalness = 0.08;
            fallback.roughness = 0.66;
            colors.set(reference, fallback);
          }
          material = fallback;
        }
        if (material instanceof MeshStandardMaterial && !reference) {
          // OCCT color-only solids omit metallicFactor, which glTF treats as polished metal.
          // These printable designs are previewed as matte material, without an environment map.
          material.metalness = 0;
          material.roughness = 0.68;
        }
        materials.add(material);
        return material;
      };
      for (const { mesh, index } of meshes) {
        let part = groups.get(index);
        if (!part) {
          part = {
            group: new Group(),
            reference: design.parts[index]?.reference ?? false,
            named: index !== -1,
            bounds: new Box3(),
          };
          groups.set(index, part);
          root.add(part.group);
        }
        // Keep the authored world transform when grouping meshes beneath a named part.
        mesh.matrix.copy(mesh.matrixWorld);
        mesh.matrixAutoUpdate = false;
        part.group.add(mesh);
        mesh.material = Array.isArray(mesh.material)
          ? mesh.material.map((material) => asPartMaterial(material, part.reference))
          : asPartMaterial(mesh.material, part.reference);
      }
      const parts = [...groups.values()];
      const bounds = new Box3();
      for (const part of parts) bounds.union(part.bounds.setFromObject(part.group));
      if (bounds.isEmpty()) {
        release(root);
        throw new Error('The preview file contains no model geometry.');
      }
      const size = bounds.getSize(new Vector3());
      const scale = 1 / (Math.max(size.x, size.y, size.z) || 1);
      const center = bounds.getCenter(new Vector3());
      root.scale.setScalar(scale);
      root.position.set(-center.x * scale, -bounds.min.y * scale, -center.z * scale);

      const firstModel = !this.model;
      this.clear();
      this.model = { root, parts, materials };
      this.scene.add(root);
      this.updatePreview(this.model, true);
      if (resetView || firstModel) this.reset();
    } catch (error) {
      if (signal.aborted) return;
      this.clear();
      throw error;
    } finally {
      if (this.fetchModel === controller) this.fetchModel = undefined;
    }
  }

  setOptions(options: PreviewOptions): void {
    const previous = this.options;
    const layoutChanged = options.exploded !== previous.exploded || options.hideReferences !== previous.hideReferences;
    this.options = options;
    if (this.model && (layoutChanged || options.section !== previous.section)) {
      this.updatePreview(this.model, layoutChanged);
    }
  }

  private updatePreview(model: Model, layoutChanged: boolean): void {
    if (layoutChanged) this.layoutParts(model);
    const { section } = this.options;
    const planes = section < 100 && !this.previewBounds.isEmpty() ? this.clippingPlanes : null;
    if (planes) {
      const { min, max } = this.previewBounds;
      this.clip.constant = min.y + (max.y - min.y) * section / 100;
    }
    for (const material of model.materials) {
      if (material.clippingPlanes === planes) continue;
      material.clippingPlanes = planes;
      material.needsUpdate = true;
    }
    this.render();
  }

  private layoutParts({ root, parts }: Model): void {
    const { exploded, hideReferences } = this.options;
    let visibleNamed = 0;
    for (const { group, reference, named } of parts) {
      group.visible = !(hideReferences && reference);
      if (group.visible && named) ++visibleNamed;
    }
    const spread = exploded && visibleNamed > 1;
    const scale = root.scale.x;
    const nextBounds = new Box3();
    const center = new Vector3();
    const direction = new Vector3();
    if (spread) {
      for (const { group, named, bounds } of parts) {
        if (group.visible && named) center.add(bounds.getCenter(direction));
      }
      center.divideScalar(visibleNamed);
    }
    let index = 0;
    this.previewBounds.makeEmpty();
    for (const { group, bounds, named } of parts) {
      group.position.set(0, 0, 0);
      if (!group.visible) continue;
      if (spread && named) {
        const angle = 2 * Math.PI * index++ / visibleNamed;
        bounds.getCenter(direction).sub(center);
        if (direction.lengthSq() * scale * scale < 0.0004) {
          group.position.set(Math.cos(angle), 0.25, Math.sin(angle)).setLength(0.27 / scale);
        } else {
          group.position.copy(direction).setLength(0.25 / scale);
          group.position.x += Math.cos(angle) * 0.06 / scale;
          group.position.z += Math.sin(angle) * 0.06 / scale;
        }
      }
      nextBounds.copy(bounds).translate(group.position);
      nextBounds.min.multiplyScalar(scale).add(root.position);
      nextBounds.max.multiplyScalar(scale).add(root.position);
      this.previewBounds.union(nextBounds);
    }
  }
}
