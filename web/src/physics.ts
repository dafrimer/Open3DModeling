import { ColliderDesc, JointData, RigidBodyDesc, World, init } from '@dimforge/rapier3d-compat';
import type { ImpulseJoint, RigidBody } from '@dimforge/rapier3d-compat';
import { Quaternion, Vector3 } from 'three';
import type { Point } from './physics-worker';

const step = 1 / 120;
const floorHalfHeight = 0.1;

// Physics uses viewport units for a visible drop. The convex hull is for floor
// contact and grabbing, not for estimating fit, material flex, or strength.
export class PhysicsPreview {
  static ready(): Promise<void> { return init(); }

  private readonly world: World;
  private readonly body: RigidBody;
  private readonly cursor: RigidBody;
  private readonly anchor = new Vector3();
  private readonly target = new Vector3();
  private readonly delta = new Vector3();
  private readonly inverse = new Quaternion();
  private readonly start: Vector3;
  private joint: ImpulseJoint | undefined;
  private previous: number | undefined;
  private elapsed = 0;

  constructor(vertices: Float32Array, center: Point, dropHeight: number) {
    const hull = ColliderDesc.convexHull(vertices);
    if (!hull) throw new Error('This part could not be prepared for rigid-body preview.');
    this.world = new World({ x: 0, y: -7, z: 0 });
    this.world.timestep = step;
    this.world.createCollider(ColliderDesc.cuboid(7, floorHalfHeight, 7)
      .setTranslation(0, -floorHalfHeight, 0).setFriction(0.75));
    this.start = new Vector3(center.x, center.y + dropHeight, center.z);
    this.body = this.world.createRigidBody(RigidBodyDesc.dynamic()
      .setTranslation(this.start.x, this.start.y, this.start.z)
      .setLinearDamping(0.18).setAngularDamping(0.25).setCcdEnabled(true));
    this.world.createCollider(hull.setFriction(0.65).setRestitution(0.18), this.body);
    this.cursor = this.world.createRigidBody(RigidBodyDesc.kinematicPositionBased());
  }

  reset(): void {
    this.release();
    this.body.setTranslation(this.start, true);
    this.body.setRotation({ x: 0, y: 0, z: 0, w: 1 }, true);
    this.body.setLinvel({ x: 0, y: 0, z: 0 }, true);
    this.body.setAngvel({ x: 0, y: 0, z: 0 }, true);
    this.previous = undefined;
    this.elapsed = 0;
  }

  grab(point: Point): void {
    const rotation = this.body.rotation();
    this.inverse.set(rotation.x, rotation.y, rotation.z, rotation.w).invert();
    const local = this.delta.copy(point).sub(this.body.translation()).applyQuaternion(this.inverse);
    this.anchor.copy(point);
    this.target.copy(point);
    this.cursor.setTranslation(point, false);
    this.cursor.setNextKinematicTranslation(point);
    this.joint = this.world.createImpulseJoint(JointData.spherical(local, { x: 0, y: 0, z: 0 }), this.body, this.cursor, true);
  }

  move(point: Point): void {
    this.target.set(Math.max(-2, Math.min(2, point.x)), Math.max(0.06, Math.min(2, point.y)), Math.max(-2, Math.min(2, point.z)));
  }

  release(): void {
    if (!this.joint) return;
    this.world.removeImpulseJoint(this.joint, true);
    this.joint = undefined;
  }

  update(time: number, position: Vector3, rotation: Quaternion): boolean {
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
    position.copy(this.body.translation());
    const q = this.body.rotation();
    rotation.set(q.x, q.y, q.z, q.w);
    if (this.joint || !this.body.isSleeping()) return true;
    this.previous = undefined;
    this.elapsed = 0;
    return false;
  }
}
