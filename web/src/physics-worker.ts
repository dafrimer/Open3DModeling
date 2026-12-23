/// <reference lib="webworker" />
import type { RigidBody } from '@dimforge/rapier3d-compat';
import type { Quaternion, Vector3 } from 'three';
import { PhysicsPreview, PhysicsSandbox } from './physics';

export type Point = Pick<Vector3, 'x' | 'y' | 'z'>;
export type PhysicsCommand =
  | { type: 'start'; vertices: Float32Array; center: Point; dropHeight: number }
  | { type: 'start-sandbox'; vertices: Float32Array; indices: Uint32Array }
  | ({ type: 'spawn'; id: number; center: Point; radius: number; halfHeight: number } &
    ({ shape: 'ball' | 'peg'; halfDepth?: number } | { shape: 'box'; halfDepth: number }))
  | { type: 'grab'; point: Point; id?: number }
  | { type: 'move'; point: Point }
  | { type: 'reset' | 'release' };
export type PhysicsEvent =
  | { type: 'pose'; id?: number; position: Point; rotation: Pick<Quaternion, 'x' | 'y' | 'z' | 'w'> }
  | { type: 'ready' | 'moving' | 'settled' }
  | { type: 'error'; message: string };

declare const self: DedicatedWorkerGlobalScope;
let simulation: PhysicsPreview | PhysicsSandbox | undefined;
let timer: number | undefined;
let wasMoving: boolean | undefined;
let readiness: Promise<void> | undefined;

function send(event: PhysicsEvent): void { self.postMessage(event); }

function reportPose(body: RigidBody, id?: number): void {
  const pose: PhysicsEvent = { type: 'pose', position: body.translation(), rotation: body.rotation() };
  if (id !== undefined) pose.id = id;
  send(pose);
}

function tick(): void {
  if (!simulation) return;
  const moving = simulation.update(performance.now(), reportPose);
  if (moving !== wasMoving) {
    wasMoving = moving;
    send({ type: moving ? 'moving' : 'settled' });
  }
  if (moving) {
    wake();
  } else {
    self.clearInterval(timer);
    timer = undefined;
  }
}

function wake(): void { timer ??= self.setInterval(tick, 1000 / 60); }

self.onmessage = async ({ data }: MessageEvent<PhysicsCommand>) => {
  if (data.type === 'start' || data.type === 'start-sandbox') {
    try {
      await (readiness ??= PhysicsPreview.ready());
      const next = data.type === 'start'
        ? new PhysicsPreview(data.vertices, data.center, data.dropHeight)
        : new PhysicsSandbox(data.vertices, data.indices);
      simulation?.dispose();
      simulation = next;
      wasMoving = undefined;
      send({ type: 'ready' });
      tick();
    } catch (error) {
      send({ type: 'error', message: error instanceof Error ? error.message : String(error) });
    }
  } else if (simulation) {
    switch (data.type) {
      case 'spawn':
        if (simulation instanceof PhysicsSandbox) {
          simulation.spawn(data);
          tick();
        }
        break;
      case 'reset': simulation.reset(); tick(); break;
      case 'grab': if (simulation.grab(data.point, data.id)) wake(); break;
      case 'move': simulation.move(data.point); break;
      case 'release': simulation.release(); break;
    }
  }
};
