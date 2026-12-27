import {
  ACESFilmicToneMapping,
  BoxGeometry,
  CanvasTexture,
  Color,
  DirectionalLight,
  Group,
  InstancedMesh,
  MathUtils,
  Matrix4,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PerspectiveCamera,
  PlaneGeometry,
  PMREMGenerator,
  QuadraticBezierCurve3,
  Quaternion,
  Raycaster,
  Scene,
  ShadowMaterial,
  SphereGeometry,
  SRGBColorSpace,
  TubeGeometry,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

import { copiesOf, FLIGHT, type Machines } from "../lib/machines";

const PLACES = [
  [-3.5, 0.9],
  [-1.8, -0.2],
  [0, -0.6],
  [1.8, -0.2],
  [3.5, 0.9],
] as const;
const TALL = 2.2;
const CARD = 2.85;
const PICTURE = new Vector3(0, 4.75, -0.6);
/** What has to be in view, whatever the shape of the canvas. */
const VIEW = { width: 9.1, height: 6.5, middle: 2.65 };
const SHARDS = 90;

const BLUE = new Color("#2f86d8");
const AMBER = new Color("#f2a72e");
const RED = new Color("#d8452f");
const DARK = new Color("#26323a");
const WHOLE = new Color("#eef3f5");
const BROKEN = new Color("#5b6870");

/** A small landscape, so that nobody's photo is needed. */
function landscape(): CanvasTexture {
  const canvas = Object.assign(document.createElement("canvas"), { width: 512, height: 320 });
  const c = canvas.getContext("2d")!;
  const sky = c.createLinearGradient(0, 0, 0, 230);
  sky.addColorStop(0, "#4d9fd1");
  sky.addColorStop(1, "#fde2ae");
  c.fillStyle = sky;
  c.fillRect(0, 0, 512, 320);
  c.fillStyle = "#fff4cc";
  c.beginPath();
  c.arc(385, 88, 28, 0, 7);
  c.fill();
  const hill = (colour: string, ...points: [number, number][]) => {
    c.fillStyle = colour;
    c.beginPath();
    c.moveTo(0, 320);
    for (const [x, y] of points) c.lineTo(x, y);
    c.lineTo(512, 320);
    c.fill();
  };
  hill("#7790a8", [0, 190], [100, 95], [180, 178], [275, 80], [385, 188], [455, 140], [512, 185]);
  hill("#45795a", [0, 222], [130, 188], [300, 226], [512, 194]);
  c.fillStyle = "#2b7ca3";
  c.fillRect(0, 256, 512, 64);
  c.fillStyle = "#c8452f";
  c.fillRect(108, 188, 56, 42);
  c.fillStyle = "#5d2a20";
  c.beginPath();
  c.moveTo(98, 190);
  c.lineTo(136, 158);
  c.lineTo(174, 190);
  c.fill();
  c.strokeStyle = "#ffffff";
  c.lineWidth = 20;
  c.strokeRect(0, 0, 512, 320);
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

export interface Show {
  update(machines: Machines): void;
  stop(): void;
}

/** Draws the computers. Everything it shows comes from `update`. It decides nothing itself. */
export function show(canvas: HTMLCanvasElement, first: Machines, calm: boolean, onPick: (at: number) => void): Show {
  const renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  let sharpness = Math.min(devicePixelRatio, 1.75);
  renderer.setPixelRatio(sharpness);

  const scene = new Scene();
  const maker = new PMREMGenerator(renderer);
  const room = new RoomEnvironment();
  const surroundings = maker.fromScene(room, 0.04);
  scene.environment = surroundings.texture;
  scene.environmentIntensity = 0.55;
  room.dispose();
  maker.dispose();

  const camera = new PerspectiveCamera(30, 1, 0.1, 60);
  const sun = new DirectionalLight("#fff3df", 2.6);
  sun.position.set(-4, 9, 6);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.radius = 5;
  sun.shadow.bias = -0.0006;
  Object.assign(sun.shadow.camera, { left: -7, right: 7, top: 7, bottom: -5, near: 1, far: 24 });
  scene.add(sun);

  const floor = new Mesh(new PlaneGeometry(40, 30), new ShadowMaterial({ opacity: 0.24 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);

  // --- shapes that all computers share ---
  const texture = landscape();
  const shell = new RoundedBoxGeometry(1.15, TALL, 1.05, 4, 0.09);
  const front = new RoundedBoxGeometry(0.97, TALL - 0.24, 0.06, 2, 0.03);
  const drawer = new RoundedBoxGeometry(0.83, 0.19, 0.05, 2, 0.02);
  const lamp = new BoxGeometry(0.16, 0.045, 0.02);
  const cardShape = new RoundedBoxGeometry(0.96, 0.6, 0.05, 2, 0.02);
  const face = new PlaneGeometry(0.9, 0.5625);
  const white = new MeshStandardMaterial({ color: WHOLE, roughness: 0.35, metalness: 0.15 });
  const black = new MeshStandardMaterial({ color: "#15242d", roughness: 0.45, metalness: 0.4 });
  const steel = new MeshStandardMaterial({ color: "#3b525f", roughness: 0.3, metalness: 0.75 });
  const paper = new MeshStandardMaterial({ color: "#ffffff", roughness: 0.6 });
  const print = new MeshBasicMaterial({ map: texture, toneMapped: false });

  function card(size = 1): Group {
    const group = new Group();
    const back = new Mesh(cardShape, paper);
    const image = new Mesh(face, print);
    image.position.z = 0.027;
    group.add(back, image);
    group.scale.setScalar(size);
    return group;
  }

  const towers = PLACES.map(([x, z], index) => {
    const group = new Group();
    group.position.set(x, 0, z);
    group.rotation.y = -x * 0.11;
    // Turns around its back edge, so that it falls backwards and stays on the floor.
    const hinge = new Group();
    hinge.position.z = -0.52;
    const body = new Group();
    body.position.set(0, TALL / 2, 0.52);
    const skin = white.clone();
    const box = new Mesh(shell, skin);
    box.castShadow = true;
    box.receiveShadow = true;
    box.userData.at = index;
    const panel = new Mesh(front, black);
    panel.position.z = 0.515;
    body.add(box, panel);
    const light = new MeshBasicMaterial({ color: BLUE, toneMapped: false });
    for (let row = 0; row < 7; row++) {
      const y = TALL / 2 - 0.32 - row * 0.26;
      const slot = new Mesh(drawer, steel);
      slot.position.set(0, y, 0.545);
      const led = new Mesh(lamp, light);
      led.position.set(0.28, y, 0.575);
      body.add(slot, led);
    }
    hinge.add(body);
    group.add(hinge);
    scene.add(group);
    const copy = card();
    copy.position.set(x, CARD, z);
    scene.add(copy);

    const link = new QuadraticBezierCurve3(
      new Vector3(PICTURE.x + x * 0.2, PICTURE.y - 0.35, PICTURE.z),
      new Vector3(x * 0.85, PICTURE.y - 0.1, z),
      new Vector3(x, CARD + 0.34, z),
    );
    const beam = new Mesh(new TubeGeometry(link, 28, 0.013, 6), new MeshBasicMaterial({ color: BLUE, transparent: true }));
    const pulse = new Mesh(new SphereGeometry(0.055, 12, 10), new MeshBasicMaterial({ color: BLUE, toneMapped: false }));
    scene.add(beam, pulse);
    const { up, copy: has } = first.list[index]!;
    return { group, hinge, skin, light, copy, link, beam, pulse, up, has, fall: up ? 0 : 1, speed: 0, rise: 1, shown: has ? 1 : 0, lift: 0 };
  });

  // The picture as people see it. It is there as long as one copy is.
  const picture = card(1.95);
  picture.position.copy(PICTURE);
  scene.add(picture);
  const own = print.clone();
  (picture.children[1] as Mesh).material = own;
  let alive = copiesOf(first) > 0 ? 1 : 0;

  const traveller = card(0.9);
  traveller.visible = false;
  scene.add(traveller);
  let flight: { path: QuadraticBezierCurve3; time: number } | null = null;

  // --- what flies about when a computer breaks ---
  const shards = new InstancedMesh(new BoxGeometry(0.1, 0.07, 0.03), new MeshStandardMaterial({ roughness: 0.4 }), SHARDS);
  shards.castShadow = true;
  shards.frustumCulled = false;
  const pieces = Array.from({ length: SHARDS }, () => ({ at: new Vector3(0, -9, 0), move: new Vector3(), turn: new Vector3(), angle: 0, life: 0 }));
  const colours = ["#eef3f5", "#15242d", "#4d9fd1", "#fde2ae", "#45795a"].map((name) => new Color(name));
  pieces.forEach((_, index) => shards.setColorAt(index, colours[index % colours.length]!));
  scene.add(shards);
  let next = 0;
  function burst(x: number, y: number, z: number, count: number) {
    if (calm) return;
    for (let made = 0; made < count; made++) {
      const piece = pieces[next++ % SHARDS]!;
      piece.at.set(x + (Math.random() - 0.5) * 0.7, y + (Math.random() - 0.5) * 0.6, z + (Math.random() - 0.5) * 0.5);
      piece.move.set((Math.random() - 0.5) * 4, 1.5 + Math.random() * 3.2, (Math.random() - 0.25) * 3.4);
      piece.turn.randomDirection();
      piece.life = 1.7 + Math.random() * 0.8;
    }
  }

  // --- pointing and pressing ---
  const ray = new Raycaster();
  const pointer = new Vector2();
  const boxes = towers.map(({ hinge }) => hinge.children[0]!.children[0]!);
  const look = new Vector2();
  let over = -1;
  function under(event: PointerEvent | MouseEvent): number {
    const { left, top, width, height } = canvas.getBoundingClientRect();
    pointer.set(((event.clientX - left) / width) * 2 - 1, 1 - ((event.clientY - top) / height) * 2);
    ray.setFromCamera(pointer, camera);
    return (ray.intersectObjects(boxes, false)[0]?.object.userData.at as number | undefined) ?? -1;
  }
  const move = (event: PointerEvent) => {
    if (event.pointerType === "touch") return;
    over = under(event);
    look.copy(pointer);
    canvas.style.cursor = over < 0 ? "" : "pointer";
    wake();
  };
  const leave = () => {
    over = -1;
    look.set(0, 0);
    wake();
  };
  const press = (event: MouseEvent) => {
    const at = under(event);
    if (at >= 0) onPick(at);
  };
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerleave", leave);
  canvas.addEventListener("click", press);

  // --- drawing, only while somebody can see it ---
  let distance = 14;
  let inView = true;
  let frame = 0;
  let before = 0;
  let clock = 0;
  let slow = 0;
  const matrix = new Matrix4();
  const quaternion = new Quaternion();
  const scale = new Vector3();
  const colour = new Color();
  const eased = (step: number, speed: number) => (calm ? 1 : 1 - Math.exp(-step * speed));

  function resize() {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    const half = Math.tan(MathUtils.degToRad(camera.fov / 2));
    distance = Math.max(VIEW.height / 2 / half, VIEW.width / 2 / half / camera.aspect) + 0.8;
    camera.updateProjectionMatrix();
    wake();
  }

  function step(seconds: number) {
    clock += seconds;
    const turn = look.x * 0.16 + (calm ? 0 : Math.sin(clock * 0.28) * 0.07);
    const rise = 0.17 - look.y * 0.07;
    const wanted = new Vector3(Math.sin(turn) * distance, VIEW.middle + Math.sin(rise) * distance, Math.cos(turn) * distance);
    camera.position.lerp(wanted, camera.position.lengthSq() ? eased(seconds, 3) : 1);
    camera.lookAt(0, VIEW.middle, 0);

    towers.forEach((tower, index) => {
      if (tower.up) {
        tower.fall += (0 - tower.fall) * eased(seconds, 7);
        tower.speed = 0;
      } else if (calm) tower.fall = 1;
      else {
        tower.speed += 7 * seconds;
        tower.fall += tower.speed * seconds;
        if (tower.fall > 1) {
          tower.fall = 1;
          tower.speed *= -0.28;
          if (Math.abs(tower.speed) < 0.3) tower.speed = 0;
        }
      }
      tower.hinge.rotation.x = -tower.fall * (Math.PI / 2);
      // Scorched once it lies there.
      tower.skin.color.copy(WHOLE).lerp(BROKEN, tower.fall ** 3);
      tower.rise += (1 - tower.rise) * eased(seconds, 5);
      tower.lift += ((over === index && tower.up ? 0.09 : 0) - tower.lift) * eased(seconds, 10);
      tower.group.position.y = tower.lift - (1 - tower.rise) * (TALL + 0.3);
      const blink = calm ? 1 : 0.72 + 0.28 * Math.sin(clock * 5 + index * 2);
      tower.light.color.copy(tower.up ? (over === index ? AMBER : BLUE) : DARK).multiplyScalar(tower.up ? blink : 1);

      tower.shown += ((tower.has ? 1 : 0) - tower.shown) * eased(seconds, tower.has ? 9 : 30);
      tower.copy.visible = tower.shown > 0.02;
      tower.copy.scale.setScalar(Math.max(tower.shown, 0.001));
      tower.copy.position.y = CARD + tower.lift + (calm ? 0 : Math.sin(clock * 1.5 + index) * 0.045);
      tower.copy.rotation.y = tower.group.rotation.y + (calm ? 0 : Math.sin(clock * 0.8 + index) * 0.12);
      tower.beam.visible = tower.copy.visible;
      tower.beam.material.opacity = 0.55 * tower.shown;
      const along = (clock * 0.42 + index * 0.21) % 1;
      tower.pulse.visible = tower.has && !calm;
      tower.pulse.position.copy(tower.link.getPoint(along < 0.5 ? along * 2 : 2 - along * 2));
    });

    const left = towers.filter(({ has }) => has).length;
    alive += ((left ? 1 : 0) - alive) * eased(seconds, 3);
    own.color.copy(colour.set("#3a4348")).lerp(new Color("#ffffff"), alive);
    picture.position.y = PICTURE.y - (1 - alive) * 0.35 + (calm ? 0 : Math.sin(clock * 0.9) * 0.05 * alive);
    picture.rotation.set(0, calm ? 0 : Math.sin(clock * 0.5) * 0.13 * alive, (1 - alive) * -0.22);

    if (flight) {
      flight.time = Math.min(flight.time + seconds / FLIGHT, 1);
      const share = calm ? 0.5 : MathUtils.smootherstep(flight.time, 0, 1);
      traveller.position.copy(flight.path.getPoint(share));
      traveller.rotation.y = calm ? 0 : share * Math.PI * 2;
    }
    traveller.visible = flight !== null;

    let falling = false;
    pieces.forEach((piece, index) => {
      if (piece.life > 0) {
        falling = true;
        piece.life -= seconds;
        piece.move.y -= 11 * seconds;
        piece.at.addScaledVector(piece.move, seconds);
        piece.angle += 7 * seconds;
        if (piece.at.y < 0.04) {
          piece.at.y = 0.04;
          piece.move.multiplyScalar(0.45);
          piece.move.y = Math.abs(piece.move.y);
        }
      }
      quaternion.setFromAxisAngle(piece.turn, piece.angle);
      matrix.compose(piece.at, quaternion, scale.setScalar(MathUtils.clamp(piece.life * 2, 0, 1)));
      shards.setMatrixAt(index, matrix);
    });
    shards.instanceMatrix.needsUpdate = true;
    shards.visible = falling;
  }

  function draw(now: number) {
    frame = 0;
    const took = before ? (now - before) / 1000 : 0;
    before = now;
    step(Math.min(took, 0.05));
    renderer.render(scene, camera);
    if (calm) {
      before = 0;
      return;
    }
    // On a slow computer, first draw less sharply, and then only when something changes.
    slow = took > 0.055 ? slow + 1 : Math.max(0, slow - 1);
    if (slow > 25) {
      slow = 0;
      if (sharpness > 1) renderer.setPixelRatio((sharpness = 1));
      else calm = true;
    }
    wake();
  }
  function wake() {
    if (!frame && inView && !document.hidden) frame = requestAnimationFrame(draw);
  }
  const sizes = new ResizeObserver(resize);
  sizes.observe(canvas);
  const views = new IntersectionObserver(([entry]) => {
    inView = entry!.isIntersecting;
    before = 0;
    wake();
  });
  views.observe(canvas);
  document.addEventListener("visibilitychange", wake);
  resize();

  return {
    update({ list, flying }) {
      list.forEach(({ up, copy }, index) => {
        const tower = towers[index]!;
        const [x, z] = PLACES[index]!;
        if (tower.up && !up) {
          burst(x, TALL * 0.6, z, 16);
          tower.light.color.copy(RED);
        }
        if (tower.has && !copy) burst(x, CARD, z, 14);
        if (!tower.up && up) {
          tower.fall = 0;
          tower.rise = calm ? 1 : 0;
        }
        if (!tower.has && copy) tower.shown = calm ? 1 : 0.9;
        tower.up = up;
        tower.has = copy;
      });
      if (!flying) flight = null;
      else if (!flight) {
        const [from, to] = [flying.from, flying.to].map((at) => new Vector3(PLACES[at]![0], CARD, PLACES[at]![1]));
        const middle = from!.clone().add(to!).multiplyScalar(0.5);
        flight = { path: new QuadraticBezierCurve3(from, middle.setY(CARD + 1.1).setZ(1.9), to), time: 0 };
      }
      wake();
    },
    stop() {
      cancelAnimationFrame(frame);
      inView = false;
      sizes.disconnect();
      views.disconnect();
      document.removeEventListener("visibilitychange", wake);
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerleave", leave);
      canvas.removeEventListener("click", press);
      scene.traverse((thing) => {
        if (!(thing instanceof Mesh)) return;
        thing.geometry.dispose();
        for (const material of [thing.material].flat()) material.dispose();
      });
      texture.dispose();
      surroundings.dispose();
      renderer.dispose();
    },
  };
}
