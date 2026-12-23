/// <reference lib="webworker" />
import { Quaternion, Vector3 } from 'three';
import { PhysicsPreview } from './physics';

export type Point = Pick<Vector3, 'x' | 'y' | 'z'>;
export type PhysicsCommand =
  | { type: 'start'; vertices: Float32Array; center: Point; dropHeight: number }
  | { type: 'grab' | 'move'; point: Point }
  | { type: 'reset' | 'release' };
export type PhysicsEvent =
  | { type: 'pose'; position: Point; rotation: Pick<Quaternion, 'x' | 'y' | 'z' | 'w'> }
  | { type: 'ready' | 'moving' | 'settled' }
  | { type: 'error'; message: string };

declare const self: DedicatedWorkerGlobalScope;
let simulation: PhysicsPreview | undefined;
let timer: number | undefined;
let wasMoving: boolean | undefined;
const position = new Vector3();
const rotation = new Quaternion();

function send(event: PhysicsEvent): void { self.postMessage(event); }

function tick(): void {
  if (!simulation) return;
  const moving = simulation.update(performance.now(), position, rotation);
  send({ type: 'pose', position, rotation: { x: rotation.x, y: rotation.y, z: rotation.z, w: rotation.w } });
  if (moving !== wasMoving) {
    wasMoving = moving;
    send({ type: moving ? 'moving' : 'settled' });
  }
  if (!moving) {
    self.clearInterval(timer);
    timer = undefined;
  }
}

function wake(): void { timer ??= self.setInterval(tick, 1000 / 60); }

self.onmessage = async ({ data }: MessageEvent<PhysicsCommand>) => {
  if (data.type === 'start') {
    try {
      await PhysicsPreview.ready();
      simulation = new PhysicsPreview(data.vertices, data.center, data.dropHeight);
      send({ type: 'ready' });
      tick();
      wake();
    } catch (error) {
      send({ type: 'error', message: error instanceof Error ? error.message : String(error) });
    }
  } else if (simulation) {
    switch (data.type) {
      case 'reset': simulation.reset(); tick(); break;
      case 'grab': simulation.grab(data.point); break;
      case 'move': simulation.move(data.point); break;
      case 'release': simulation.release(); break;
    }
    wake();
  }
};
