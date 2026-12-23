import { ColliderDesc, JointData, RigidBodyDesc, TriMeshFlags, World, init } from '@dimforge/rapier3d-compat';
import type { ImpulseJoint, RigidBody } from '@dimforge/rapier3d-compat';
import { Quaternion, Vector3 } from 'three';
import type { PhysicsCommand, Point } from './physics-worker';

const step = 1 / 120;
const floorHalfHeight = 0.1;

type ReportPose = (body: RigidBody, id?: number) => void;

abstract class PhysicsScene {
  static ready(): Promise<void> { return init(); }

  protected readonly world = new World({ x: 0, y: -7, z: 0 });
  private readonly cursor: RigidBody;
  private readonly anchor = new Vector3();
  private readonly target = new Vector3();
  private readonly delta = new Vector3();
  private readonly inverse = new Quaternion();
  private joint: ImpulseJoint | undefined;
  private grabbed: RigidBody | undefined;
  private previous: number | undefined;
  private elapsed = 0;

  constructor() {
    this.world.timestep = step;
    this.world.createCollider(ColliderDesc.cuboid(7, floorHalfHeight, 7)
      .setTranslation(0, -floorHalfHeight, 0).setFriction(0.75));
    this.cursor = this.world.createRigidBody(RigidBodyDesc.kinematicPositionBased());
  }

  protected abstract bodyForGrab(id?: number): RigidBody | undefined;
  protected abstract reportPoses(report: ReportPose): boolean;
  abstract reset(): void;

  dispose(): void { this.world.free(); }

  protected resetClock(): void {
    this.previous = undefined;
    this.elapsed = 0;
  }

  protected removeBody(body: RigidBody): void {
    if (this.grabbed === body) this.release();
    this.world.removeRigidBody(body);
  }

  grab(point: Point, id?: number): boolean {
    const body = this.bodyForGrab(id);
    if (!body) return false;
    this.release();
    const rotation = body.rotation();
    this.inverse.set(rotation.x, rotation.y, rotation.z, rotation.w).invert();
    const local = this.delta.copy(point).sub(body.translation()).applyQuaternion(this.inverse);
    this.anchor.copy(point);
    this.target.copy(point);
    this.cursor.setTranslation(point, false);
    this.cursor.setNextKinematicTranslation(point);
    this.joint = this.world.createImpulseJoint(JointData.spherical(local, { x: 0, y: 0, z: 0 }), body, this.cursor, true);
    this.grabbed = body;
    return true;
  }

  move(point: Point): void {
    this.target.set(Math.max(-2, Math.min(2, point.x)), Math.max(0.06, Math.min(2, point.y)), Math.max(-2, Math.min(2, point.z)));
  }

  release(): void {
    if (!this.joint) return;
    this.world.removeImpulseJoint(this.joint, true);
    this.joint = undefined;
    this.grabbed = undefined;
  }

  update(time: number, report: ReportPose): boolean {
    this.elapsed += Math.min((time - (this.previous ?? time - 1000 * step)) / 1000, 4 * step);
    this.previous = time;
    while (this.elapsed >= step) {
      if (this.joint) {
        this.anchor.add(this.delta.subVectors(this.target, this.anchor).clampLength(0, 3 * step));
        this.cursor.setNextKinematicTranslation(this.anchor);
      }
      this.world.step();
      this.elapsed -= step;
    }
    const moving = this.reportPoses(report) || !!this.joint;
    if (!moving) this.resetClock();
    return moving;
  }
}

// Physics uses viewport units for a visible drop. The convex hull is for floor
// contact and grabbing, not for estimating fit, material flex, or strength.
export class PhysicsPreview extends PhysicsScene {
  private readonly body: RigidBody;
  private readonly start: Vector3;

  constructor(vertices: Float32Array, center: Point, dropHeight: number) {
    const hull = ColliderDesc.convexHull(vertices);
    if (!hull) throw new Error('This part could not be prepared for rigid-body preview.');
    super();
    this.start = new Vector3(center.x, center.y + dropHeight, center.z);
    this.body = this.world.createRigidBody(RigidBodyDesc.dynamic()
      .setTranslation(this.start.x, this.start.y, this.start.z)
      .setLinearDamping(0.18).setAngularDamping(0.25).setCcdEnabled(true));
    this.world.createCollider(hull.setFriction(0.65).setRestitution(0.18), this.body);
  }

  reset(): void {
    this.release();
    this.body.setTranslation(this.start, true);
    this.body.setRotation({ x: 0, y: 0, z: 0, w: 1 }, true);
    this.body.setLinvel({ x: 0, y: 0, z: 0 }, true);
    this.body.setAngvel({ x: 0, y: 0, z: 0 }, true);
    this.resetClock();
  }

  protected bodyForGrab(): RigidBody { return this.body; }

  protected reportPoses(report: ReportPose): boolean {
    report(this.body);
    return !this.body.isSleeping();
  }
}

export class PhysicsSandbox extends PhysicsScene {
  private readonly props = new Map<number, { body: RigidBody; active: boolean }>();

  constructor(vertices: Float32Array, indices: Uint32Array) {
    super();
    // Props are small compared to the viewport. Keep contact tolerances below
    // the clearance of a close fit, and substep CCD during fast grabs/drops.
    this.world.lengthUnit = 0.1;
    this.world.numSolverIterations = 8;
    this.world.maxCcdSubsteps = 4;
    this.world.createCollider(ColliderDesc.trimesh(vertices, indices, TriMeshFlags.FIX_INTERNAL_EDGES).setFriction(0.75));
  }

  spawn({ id, shape, center, radius, halfHeight, halfDepth }: Extract<PhysicsCommand, { type: 'spawn' }>): void {
    const existing = this.props.get(id);
    if (existing) this.removeBody(existing.body);
    const desc = RigidBodyDesc.dynamic().setTranslation(center.x, center.y, center.z)
      .setLinearDamping(0.18).setAngularDamping(0.25).setCcdEnabled(true);
    if (shape === 'peg') desc.lockRotations();
    const body = this.world.createRigidBody(desc);
    const collider = shape === 'box' ? ColliderDesc.cuboid(radius, halfHeight, halfDepth)
      : shape === 'peg' ? ColliderDesc.cylinder(halfHeight, radius)
      : ColliderDesc.ball(radius).setRestitution(0.15);
    this.world.createCollider(collider.setFriction(0.65), body);
    this.props.set(id, { body, active: true });
  }

  reset(): void {
    this.release();
    for (const { body } of this.props.values()) this.removeBody(body);
    this.props.clear();
    this.resetClock();
  }

  protected bodyForGrab(id?: number): RigidBody | undefined {
    return id === undefined ? undefined : this.props.get(id)?.body;
  }

  protected reportPoses(report: ReportPose): boolean {
    let moving = false;
    for (const [id, prop] of this.props) {
      const active = !prop.body.isSleeping();
      // Publish the last simulated pose before announcing that everything settled.
      if (active || prop.active) report(prop.body, id);
      prop.active = active;
      moving ||= active;
    }
    return moving;
  }
}
