import {
  Box3, BoxGeometry, CylinderGeometry, DirectionalLight, GridHelper, Group, HemisphereLight, Material, MathUtils, Mesh, MeshBasicMaterial,
  MeshStandardMaterial, NeutralToneMapping, Object3D, PerspectiveCamera, Plane, PlaneGeometry, PropertyBinding,
  Raycaster, Scene, SphereGeometry, Texture, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { artifactUrl } from './api';
import type { Design, FitScene, SandboxProp } from './api';
import type { PhysicsCommand, PhysicsEvent } from './physics-worker';
import { triangleMesh } from './sandbox-geometry';
import type { PegTarget } from './sandbox-geometry';

export interface PreviewOptions {
  section: number;
  exploded: boolean;
  hideReferences: boolean;
  bedSize: number;
  fit: boolean;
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
  bounds: Box3;
  printableBounds: Box3;
  fit?: { scene: FitScene; part: ModelPart; approach: Vector3 };
}

interface Sandbox {
  group: Group;
  props: Map<number, Mesh>;
  bounds: Box3;
}

const defaultView = new Vector3(1.3, 0.92, 1.45).normalize();
const printView = new Vector3(0.7, 1.5, 1.1).normalize();
const sandboxView = new Vector3(0.7, 1.55, 1.65).normalize();
const fullPreview: PreviewOptions = { section: 100, exploded: false, hideReferences: false, bedSize: 0, fit: false };
const bedWidth = 1.45;
const dropHeight = 0.5;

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
  private readonly baseGrid = new Group();
  private readonly printBed = new Group();
  private readonly bodyOffset = new Vector3();
  private readonly pointer = new Vector2();
  private readonly ray = new Raycaster();
  private readonly dragPlane = new Plane();
  private readonly dragPoint = new Vector3();
  private dragPointer: number | undefined;
  private physics: Worker | undefined;
  private sandbox: Sandbox | undefined;
  private model: Model | undefined;
  private fetchModel: AbortController | undefined;
  private options = fullPreview;
  private fitProgress = 0;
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
    canvas.addEventListener('pointerdown', this.grab, true);
    canvas.addEventListener('pointermove', this.drag, true);
    canvas.addEventListener('lostpointercapture', this.releaseGrab);

    const minorGrid = new GridHelper(14, 140, 0xd4dbe8, 0xe7ebf3);
    const majorGrid = new GridHelper(14, 28, 0xcbd4e4, 0xdbe2ee);
    minorGrid.position.y = -0.003;
    majorGrid.position.y = -0.002;
    this.baseGrid.add(minorGrid, majorGrid);
    const bedGrid = new GridHelper(bedWidth, 20, 0x869ab6, 0xb9c9dd);
    bedGrid.position.y = -0.003;
    const plate = new Mesh(new PlaneGeometry(bedWidth, bedWidth), new MeshBasicMaterial({ color: 0xe9eff7 }));
    plate.rotation.x = -Math.PI / 2;
    plate.position.y = -0.004;
    this.printBed.add(plate, bedGrid);
    this.printBed.visible = false;
    this.scene.add(this.baseGrid, this.printBed, new HemisphereLight(0xffffff, 0x9ca6c4, 2.1));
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
    const direction = this.sandbox ? sandboxView : this.options.bedSize ? printView : defaultView;
    this.camera.position.copy(this.controls.target).addScaledVector(direction, distance);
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
    this.stopPhysics();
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
      const printableBounds = new Box3();
      for (const part of parts) if (!part.reference) printableBounds.union(part.bounds);
      const firstModel = !this.model;
      const scene = design.scene;
      const movingIndex = scene ? names.get(scene.part) : undefined;
      const movingPart = movingIndex === undefined ? undefined : groups.get(movingIndex);
      const fit = scene && movingPart ? {
        scene, part: movingPart, approach: new Vector3(...scene.approach).multiplyScalar(0.001),
      } : undefined;
      this.clear();
      this.fitProgress = 0;
      this.model = { root, parts, materials, bounds, printableBounds, fit };
      this.scene.add(root);
      this.updatePreview(this.model, true);
      if (resetView || firstModel || this.options.bedSize || (this.options.fit && fit)) this.reset();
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
    const bedChanged = options.bedSize !== previous.bedSize;
    const fitChanged = !!this.model?.fit && options.fit !== previous.fit;
    const layoutChanged = bedChanged || fitChanged || options.exploded !== previous.exploded || options.hideReferences !== previous.hideReferences;
    this.options = options;
    if (this.model && (layoutChanged || options.section !== previous.section)) {
      this.updatePreview(this.model, layoutChanged);
      if (bedChanged || fitChanged) this.reset();
    }
  }

  get fitScene(): FitScene | undefined { return this.model?.fit?.scene; }

  setFitProgress(progress: number): void {
    const fit = this.model?.fit;
    if (!fit || !this.options.fit || progress === this.fitProgress) return;
    this.fitProgress = progress;
    fit.part.group.position.copy(fit.approach).multiplyScalar(1 - progress);
    this.render();
  }

  startPhysics(onReady: () => void, onMotion: (moving: boolean) => void, onError: (message: string) => void): void {
    const model = this.model;
    if (!model) return;
    if (this.physics) {
      this.endDrag();
      this.sendPhysics({ type: 'reset' });
      this.reset();
      onReady();
      return;
    }
    const center = this.previewBounds.getCenter(new Vector3());
    const meshes = model.parts.filter((part) => !part.reference).flatMap(({ group }) => group.children as Mesh[]);
    const vertices = new Float32Array(meshes.reduce((count, mesh) => count + mesh.geometry.attributes.position.count * 3, 0));
    model.root.updateMatrixWorld(true);
    const vertex = new Vector3();
    let offset = 0;
    for (const mesh of meshes) {
      const positions = mesh.geometry.attributes.position;
      for (let i = 0; i < positions.count; ++i) {
        vertex.set(positions.getX(i), positions.getY(i), positions.getZ(i)).applyMatrix4(mesh.matrixWorld).sub(center);
        vertices[offset++] = vertex.x;
        vertices[offset++] = vertex.y;
        vertices[offset++] = vertex.z;
      }
    }
    this.bodyOffset.copy(model.root.position).sub(center);
    this.startWorker({ type: 'start', center, vertices, dropHeight }, [vertices.buffer], () => {
      this.previewBounds.max.y += dropHeight;
      this.reset();
      onReady();
    }, onMotion, onError);
  }

  startSandbox(onReady: () => void, onMotion: (moving: boolean) => void, onError: (message: string) => void): void {
    const model = this.model;
    if (!model) return;
    const meshes = model.parts.filter((part) => !part.reference).flatMap(({ group }) => group.children as Mesh[]);
    model.root.updateMatrixWorld(true);
    const { vertices, indices } = triangleMesh(meshes);
    const group = new Group();
    this.sandbox = { group, props: new Map(), bounds: this.previewBounds.clone() };
    this.scene.add(group);
    this.startWorker({ type: 'start-sandbox', vertices, indices }, [vertices.buffer, indices.buffer], () => {
      this.previewBounds.max.y += 0.68;
      this.reset();
      onReady();
    }, onMotion, onError);
  }

  sandboxPeg(id: number, target: PegTarget, diameter: number): void {
    if (!this.model || !this.sandbox) return;
    const root = this.model.root;
    const scale = root.scale.x * 0.001;
    const radius = diameter * scale / 2;
    const halfHeight = Math.min(80, target.diameter * 4) * scale / 2;
    const center = new Vector3(root.position.x + target.x * scale,
      this.sandbox.bounds.max.y + halfHeight + 0.07, root.position.z + target.z * scale);
    this.spawnProp(id, 'peg', center, radius, halfHeight);
  }

  sandboxBall(id: number): void {
    if (!this.sandbox) return;
    const { min, max } = this.sandbox.bounds;
    const offset = -id - 1;
    const center = new Vector3(min.x + (max.x - min.x) * (0.25 + 0.25 * (offset % 3)),
      max.y + 0.24 + 0.15 * Math.floor(offset / 3), MathUtils.lerp(min.z, max.z, 0.65));
    this.spawnProp(id, 'ball', center, 0.065, 0.065);
  }

  sandboxSuggested(props: readonly SandboxProp[]): void {
    if (!this.model || !this.sandbox) return;
    const scale = this.model.root.scale.x * 0.001;
    const { min, max } = this.sandbox.bounds;
    const stage: Array<{ center: Vector3; radius: number; height: number; depth: number }> = [];
    props.forEach(({ shape, position, size }, index) => {
      const radius = size[0] * scale / 2;
      const depth = size[1] * scale / 2;
      const height = size[2] * scale / 2;
      const center = new Vector3(MathUtils.lerp(min.x, max.x, position[0]), max.y + height + 0.07,
        MathUtils.lerp(min.z, max.z, position[1]));
      for (const prior of stage) {
        if (Math.abs(center.x - prior.center.x) < radius + prior.radius && Math.abs(center.z - prior.center.z) < depth + prior.depth) {
          center.y = Math.max(center.y, prior.center.y + prior.height + height + 0.05);
        }
      }
      stage.push({ center, radius, height, depth });
      this.spawnProp(20 + index, shape, center, radius, height, depth);
    });
    const point = new Vector3();
    for (const { center, radius, height, depth } of stage) {
      this.previewBounds.expandByPoint(point.set(center.x - radius, center.y - height, center.z - depth));
      this.previewBounds.expandByPoint(point.set(center.x + radius, center.y + height, center.z + depth));
    }
    this.reset();
  }

  sandboxBottom(id: number): number | undefined {
    const prop = this.sandbox?.props.get(id);
    if (!this.model || !prop) return undefined;
    return Math.max(0, (prop.position.y - prop.userData.halfHeight) / (this.model.root.scale.x * 0.001));
  }

  resetSandbox(): void {
    if (!this.sandbox) return;
    this.endDrag();
    this.sendPhysics({ type: 'reset' });
    release(this.sandbox.group);
    this.sandbox.group.clear();
    this.sandbox.props.clear();
    if (this.model) this.updatePreview(this.model, true);
    this.previewBounds.max.y += 0.68;
    this.reset();
  }

  private spawnProp(id: number, shape: SandboxProp['shape'], center: Vector3, radius: number, halfHeight: number, halfDepth = radius): void {
    const sandbox = this.sandbox;
    if (!sandbox) return;
    const previous = sandbox.props.get(id);
    if (previous) {
      this.endDrag();
      sandbox.group.remove(previous);
      release(previous);
    }
    const geometry = shape === 'ball' ? new SphereGeometry(radius, 24, 16) : shape === 'peg'
      ? new CylinderGeometry(radius, radius, halfHeight * 2, 32) : new BoxGeometry(radius * 2, halfHeight * 2, halfDepth * 2);
    const colors = [0xc86128, 0x167f71, 0xca416d];
    const prop = new Mesh(geometry, new MeshStandardMaterial({ color: colors[(Math.abs(id) - 1) % colors.length], roughness: 0.6 }));
    prop.userData = { id, halfHeight };
    prop.position.copy(center);
    sandbox.props.set(id, prop);
    sandbox.group.add(prop);
    this.sendPhysics({ type: 'spawn', id, shape, center, radius, halfHeight, halfDepth });
    this.render();
  }

  private startWorker(command: PhysicsCommand, transfer: Transferable[], onReady: () => void,
    onMotion: (moving: boolean) => void, onError: (message: string) => void): void {
    const worker = new Worker(new URL('./physics-worker.ts', import.meta.url), { type: 'module' });
    this.physics = worker;
    worker.onmessage = ({ data }: MessageEvent<PhysicsEvent>) => {
      if (this.physics !== worker) return;
      if (data.type === 'error') {
        onError(data.message);
      } else if (data.type === 'ready') {
        onReady();
      } else if (data.type === 'moving' || data.type === 'settled') {
        onMotion(data.type === 'moving');
      } else if (data.type === 'pose') {
        const object = data.id === undefined ? this.model?.root : this.sandbox?.props.get(data.id);
        if (!object) return;
        const { position, quaternion } = object;
        const { x, y, z, w } = data.rotation;
        quaternion.set(x, y, z, w);
        if (data.id === undefined) position.copy(this.bodyOffset).applyQuaternion(quaternion).add(data.position);
        else position.copy(data.position);
        this.render();
      }
    };
    worker.onerror = ({ message }) => {
      if (this.physics === worker) onError(message || 'The physics worker did not load.');
    };
    worker.postMessage(command, transfer);
  }

  private sendPhysics(command: PhysicsCommand): void { this.physics?.postMessage(command); }

  private endDrag(): void {
    if (this.dragPointer === undefined) return;
    this.renderer.domElement.releasePointerCapture(this.dragPointer);
    this.releaseGrab();
  }

  stopPhysics(): void {
    if (!this.physics && !this.sandbox) return;
    this.physics?.terminate();
    this.physics = undefined;
    this.endDrag();
    if (this.sandbox) {
      this.scene.remove(this.sandbox.group);
      release(this.sandbox.group);
      this.sandbox = undefined;
    }
    if (this.model) this.updatePreview(this.model, true);
  }

  private aim(event: PointerEvent): void {
    const rect = this.renderer.domElement.getBoundingClientRect();
    this.pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, 1 - (event.clientY - rect.top) / rect.height * 2);
    this.ray.setFromCamera(this.pointer, this.camera);
  }

  private grab = (event: PointerEvent): void => {
    if (!this.physics || !this.model || !event.isPrimary || event.button !== 0 || this.dragPointer !== undefined) return;
    this.aim(event);
    const targets = this.sandbox?.group.children ?? this.model.parts.filter((part) => !part.reference).map((part) => part.group);
    const hit = this.ray.intersectObjects(targets)[0];
    if (!hit) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    this.dragPointer = event.pointerId;
    this.controls.enabled = false;
    this.renderer.domElement.setPointerCapture(event.pointerId);
    this.dragPlane.setFromNormalAndCoplanarPoint(this.camera.getWorldDirection(this.dragPoint), hit.point);
    this.sendPhysics({ type: 'grab', point: hit.point, id: this.sandbox ? hit.object.userData.id : undefined });
    this.render();
  };

  private drag = (event: PointerEvent): void => {
    if (!this.physics || this.dragPointer !== event.pointerId) return;
    this.aim(event);
    if (this.ray.ray.intersectPlane(this.dragPlane, this.dragPoint)) this.sendPhysics({ type: 'move', point: this.dragPoint });
  };

  private releaseGrab = (): void => {
    if (this.dragPointer === undefined) return;
    this.dragPointer = undefined;
    this.controls.enabled = true;
    this.sendPhysics({ type: 'release' });
  };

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

  private layoutParts({ root, parts, bounds, printableBounds, fit }: Model): void {
    const { exploded, hideReferences, bedSize } = this.options;
    const activeFit = this.options.fit ? fit : undefined;
    const activeBounds = (bedSize || hideReferences) && !printableBounds.isEmpty() ? printableBounds : bounds;
    const size = activeBounds.getSize(new Vector3());
    const scale = bedSize ? bedWidth * 1000 / bedSize : 1 / Math.max(size.x, size.y, size.z);
    const center = activeBounds.getCenter(new Vector3());
    root.quaternion.identity();
    root.scale.setScalar(scale);
    root.position.set(-center.x * scale, -activeBounds.min.y * scale, -center.z * scale);
    this.printBed.visible = !!bedSize;
    this.baseGrid.visible = !bedSize;
    let visibleNamed = 0;
    for (const { group, reference, named } of parts) {
      group.visible = !((hideReferences || bedSize) && reference);
      if (group.visible && named) ++visibleNamed;
    }
    const spread = exploded && visibleNamed > 1;
    const nextBounds = new Box3();
    const direction = new Vector3();
    if (spread) {
      center.set(0, 0, 0);
      for (const { group, named, bounds } of parts) {
        if (group.visible && named) center.add(bounds.getCenter(direction));
      }
      center.divideScalar(visibleNamed);
    }
    let index = 0;
    this.previewBounds.makeEmpty();
    for (const part of parts) {
      const { group, bounds, named } = part;
      group.position.set(0, 0, 0);
      if (!group.visible) continue;
      if (activeFit?.part === part) {
        group.position.copy(activeFit.approach).multiplyScalar(1 - this.fitProgress);
        // Frame the complete sweep, not just the current pose.
        const remaining = 1 - activeFit.scene.limit;
        nextBounds.copy(bounds).translate(activeFit.approach);
        nextBounds.min.min(direction.copy(bounds.min).addScaledVector(activeFit.approach, remaining));
        nextBounds.max.max(direction.copy(bounds.max).addScaledVector(activeFit.approach, remaining));
      } else {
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
      }
      nextBounds.min.multiplyScalar(scale).add(root.position);
      nextBounds.max.multiplyScalar(scale).add(root.position);
      this.previewBounds.union(nextBounds);
    }
    if (bedSize) {
      const half = bedWidth / 2;
      this.previewBounds.expandByPoint(center.set(-half, 0, -half));
      this.previewBounds.expandByPoint(center.set(half, 0, half));
    }
  }
}
