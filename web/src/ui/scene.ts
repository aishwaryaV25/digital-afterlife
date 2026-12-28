import {
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  DirectionalLight,
  Fog,
  Group,
  HalfFloatType,
  InstancedMesh,
  MathUtils,
  Matrix4,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PerspectiveCamera,
  NoToneMapping,
  PlaneGeometry,
  Points,
  PointsMaterial,
  PMREMGenerator,
  QuadraticBezierCurve3,
  Quaternion,
  Raycaster,
  Scene,
  SphereGeometry,
  SRGBColorSpace,
  TubeGeometry,
  Vector2,
  Vector3,
  WebGLRenderer,
  WebGLRenderTarget,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { Reflector } from "three/addons/objects/Reflector.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";

import { copiesOf, FLIGHT, type Machines } from "../lib/machines";

const APART = 1.77;
/** On an arc, so that all of them face whoever looks. */
const place = (index: number, of: number): [x: number, z: number] => {
  const x = (index - (of - 1) / 2) * APART;
  return [x, -0.6 + 0.12 * x * x];
};
const TALL = 2.2;
const CARD = 2.85;
const PICTURE = new Vector3(0, 4.75, -0.6);
/** What has to be in view, whatever the shape of the canvas. */
const viewOf = (computers: number, picture: boolean) => ({
  width: (computers - 1) * APART + 2,
  height: picture ? 6.5 : 3,
  middle: picture ? 2.65 : 1.05,
});
const SHARDS = 90;

/** The colour of the dark around it. The page around the canvas has the same: --night in tokens.css. */
const NIGHT = "#0b161d";

/**
 * Where the camera is in each part of the story: how far to the side and up it stands, how near compared with seeing
 * everything, and which point it looks at.
 */
const SHOTS = [
  { side: -0.34, up: 0.1, near: 0.72, at: [0, 3.5, 0] },
  { side: 0.26, up: 0.2, near: 0.96, at: [0, 2.7, 0] },
  { side: 0.2, up: 0.14, near: 0.6, at: [-0.5, 1.35, 0] },
  { side: -0.26, up: 0.22, near: 0.82, at: [-1.1, 2.2, 0] },
  { side: 0, up: 0.17, near: 1, at: [0, 2.65, 0] },
] as const;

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

/** The number on the front of a computer. */
function plate(text: string): CanvasTexture {
  const canvas = Object.assign(document.createElement("canvas"), { width: 256, height: 64 });
  const c = canvas.getContext("2d")!;
  c.fillStyle = "#eef3f5";
  c.fillRect(0, 0, 256, 64);
  c.fillStyle = "#12252e";
  c.font = `700 ${text.length > 3 ? 40 : 54}px "Archivo Variable", "Segoe UI", sans-serif`;
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.fillText(text, 128, 35, 236);
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

export interface Options {
  labels: string[];
  /** The picture whose copies they keep. Otherwise only the computers are shown. */
  picture?: boolean;
  /** Told while the page scrolls. The picture stands beside or above the words. */
  story?: boolean;
  /** For people who ask for less motion. */
  calm: boolean;
  onPick?: (at: number) => void;
}

export interface Show {
  /** Moves the camera along the story, from 0 for its first part. */
  look(part: number): void;
  update(machines: Machines): void;
  stop(): void;
}

/** Draws the computers. Everything it shows comes from `update`. It decides nothing itself. */
export function show(canvas: HTMLCanvasElement, first: Machines, options: Options): Show {
  const { labels, onPick, picture: withPicture = false } = options;
  let { calm } = options;
  const VIEW = viewOf(first.list.length, withPicture);
  const places = first.list.map((_, index) => place(index, first.list.length));
  const plates = labels.map(plate);
  const renderer = new WebGLRenderer({ canvas, antialias: false });
  // The background has to stay exactly the colour of the page.
  renderer.toneMapping = NoToneMapping;
  renderer.shadowMap.enabled = true;
  let sharpness = Math.min(devicePixelRatio, 1.75);
  renderer.setPixelRatio(sharpness);

  const scene = new Scene();
  scene.background = new Color(NIGHT);
  const fog = new Fog(NIGHT, 14, 34);
  scene.fog = fog;
  const maker = new PMREMGenerator(renderer);
  const room = new RoomEnvironment();
  const surroundings = maker.fromScene(room, 0.04);
  scene.environment = surroundings.texture;
  scene.environmentIntensity = 0.32;
  room.dispose();
  maker.dispose();

  const camera = new PerspectiveCamera(30, 1, 0.1, 60);
  const sun = new DirectionalLight("#fff0d8", 1.5);
  sun.position.set(-4, 9, 6);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.radius = 5;
  sun.shadow.bias = -0.0006;
  Object.assign(sun.shadow.camera, { left: -7, right: 7, top: 7, bottom: -5, near: 1, far: 24 });
  scene.add(sun);
  // From behind, so that edges stand out against the dark.
  const rim = new DirectionalLight("#5fb0ff", 1.3);
  rim.position.set(5, 5, -8);
  scene.add(rim);

  const mirror = new Reflector(new PlaneGeometry(60, 50), { textureWidth: 640, textureHeight: 640, color: "#7f7f7f" });
  mirror.rotation.x = -Math.PI / 2;
  mirror.position.y = -0.012;
  scene.add(mirror);
  const floor = new Mesh(
    new PlaneGeometry(60, 50),
    new MeshStandardMaterial({ color: "#0f1f29", roughness: 0.95, metalness: 0, transparent: true, opacity: 0.8, envMapIntensity: 0.2 }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);

  // Dust in the light.
  const specks = new BufferGeometry();
  const spots = new Float32Array(150 * 3).map((_, index) => (index % 3 === 1 ? Math.random() * 7 : (Math.random() - 0.5) * 16));
  specks.setAttribute("position", new BufferAttribute(spots, 3));
  const dust = new Points(specks, new PointsMaterial({ color: "#9fd0ff", size: 0.03, transparent: true, opacity: 0.55, depthWrite: false }));
  dust.visible = !calm;
  scene.add(dust);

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

  const towers = places.map(([x, z], index) => {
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
    const sign = new Mesh(new PlaneGeometry(0.8, 0.2), new MeshBasicMaterial({ map: plates[index]!, toneMapped: false }));
    sign.position.set(0, TALL / 2 - 0.3, 0.552);
    body.add(sign);
    for (let row = 1; row < 7; row++) {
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
    const beam = new Mesh(new TubeGeometry(link, 28, 0.013, 6), new MeshBasicMaterial({ color: BLUE.clone().multiplyScalar(1.7), transparent: true }));
    const pulse = new Mesh(new SphereGeometry(0.055, 12, 10), new MeshBasicMaterial({ color: BLUE.clone().multiplyScalar(4), toneMapped: false }));
    scene.add(beam, pulse);
    const { up, copy: has } = first.list[index]!;
    return { group, hinge, skin, light, copy, link, beam, pulse, up, has, fall: up ? 0 : 1, speed: 0, rise: 1, shown: has ? 1 : 0, lift: 0, arrived: 1 };
  });

  // The picture as people see it. It is there as long as one copy is.
  const picture = card(1.95);
  picture.position.copy(PICTURE);
  picture.visible = withPicture;
  scene.add(picture);
  const own = print.clone();
  (picture.children[1] as Mesh).material = own;
  let lost = withPicture && copiesOf(first) === 0 && options.story !== true;
  let alive = lost ? 0 : 1;

  const traveller = card(0.9);
  traveller.visible = false;
  scene.add(traveller);
  let flight: { path: QuadraticBezierCurve3; time: number; to: number } | null = null;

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
    over = onPick ? under(event) : -1;
    if (!onPick) under(event);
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
    if (at >= 0) onPick?.(at);
  };
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerleave", leave);
  canvas.addEventListener("click", press);

  // --- drawing, only while somebody can see it ---
  let distance = 14;
  let part = 0;
  const target = new Vector3(0, VIEW.middle, 0);
  const composer = new EffectComposer(renderer, new WebGLRenderTarget(1, 1, { type: HalfFloatType, samples: 4 }));
  composer.addPass(new RenderPass(scene, camera));
  // Only what is brighter than white glows, and that is only the lights.
  const bloom = new UnrealBloomPass(new Vector2(256, 256), 0.5, 0.55, 1);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());
  let inView = true;
  let frame = 0;
  let before = 0;
  let clock = 0;
  let slow = 0;
  let drawn = 0;
  const matrix = new Matrix4();
  const quaternion = new Quaternion();
  const scale = new Vector3();
  const colour = new Color();
  const eased = (step: number, speed: number) => (calm ? 1 : 1 - Math.exp(-step * speed));

  function resize() {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    composer.setPixelRatio(sharpness);
    composer.setSize(width, height);
    // A glow is soft anyway, and half the size is a quarter of the work.
    bloom.setSize((width * sharpness) / 2, (height * sharpness) / 2);
    camera.aspect = width / height;
    const half = Math.tan(MathUtils.degToRad(camera.fov / 2));
    // The words of the story take the left side, or the lower half on a narrow screen.
    const wide = width > 900;
    const [across, down] = options.story ? (wide ? [0.62, 0.9] : [1, 0.52]) : [1, 1];
    distance = Math.max(VIEW.height / 2 / half / down, VIEW.width / 2 / half / camera.aspect / across) + 0.8;
    // Begins behind the computers, however far away they are on a narrow screen.
    fog.near = distance + 1;
    fog.far = distance + 20;
    if (options.story) camera.setViewOffset(width, height, wide ? -width * 0.19 : 0, wide ? 0 : height * 0.22, width, height);
    camera.updateProjectionMatrix();
    wake();
  }

  function step(seconds: number) {
    clock += seconds;
    const turn = look.x * 0.16 + (calm ? 0 : Math.sin(clock * 0.28) * 0.07);
    const rise = 0.17 - look.y * 0.07;
    let [side, up, near] = [turn, rise, 1];
    const aim = new Vector3(0, VIEW.middle, 0);
    if (options.story) {
      const now = calm ? Math.round(part) : part;
      const [one, two] = [SHOTS[Math.floor(now)]!, SHOTS[Math.min(Math.floor(now) + 1, SHOTS.length - 1)]!];
      const share = MathUtils.smoothstep(now % 1, 0, 1);
      side += MathUtils.lerp(one.side, two.side, share);
      up = MathUtils.lerp(one.up, two.up, share) - look.y * 0.05;
      near = MathUtils.lerp(one.near, two.near, share);
      aim.fromArray(one.at).lerp(new Vector3().fromArray(two.at), share);
    }
    const wanted = new Vector3(Math.sin(side), Math.sin(up), Math.cos(side)).multiplyScalar(distance * near).add(aim);
    wanted.y = Math.max(wanted.y, 0.5);
    const pace = camera.position.lengthSq() ? eased(seconds, 4) : 1;
    camera.position.lerp(wanted, pace);
    target.lerp(aim, pace);
    camera.lookAt(target);
    dust.rotation.y = clock * 0.015;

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
      tower.light.color.copy(tower.up ? (over === index ? AMBER : BLUE) : DARK).multiplyScalar(tower.up ? 2.4 * blink : 1);

      tower.shown += ((tower.has ? 1 : 0) - tower.shown) * eased(seconds, tower.has ? 9 : 30);
      tower.copy.visible = tower.shown > 0.02;
      tower.copy.scale.setScalar(Math.max(tower.shown, 0.001));
      tower.arrived = calm ? 1 : Math.min(tower.arrived + seconds / 1.1, 1);
      const [x, z] = places[index]!;
      if (tower.arrived < 1) {
        // Out of the picture and down to its computer.
        const share = MathUtils.smootherstep(tower.arrived, 0, 1);
        tower.copy.position.copy(tower.link.getPoint(share)).lerp(new Vector3(x, CARD, z), share);
        tower.copy.rotation.y = tower.group.rotation.y + (1 - share) * Math.PI;
      } else {
        tower.copy.position.set(x, CARD + tower.lift + (calm ? 0 : Math.sin(clock * 1.5 + index) * 0.045), z);
        tower.copy.rotation.y = tower.group.rotation.y + (calm ? 0 : Math.sin(clock * 0.8 + index) * 0.12);
      }
      tower.beam.visible = tower.copy.visible;
      tower.beam.material.opacity = 0.55 * tower.shown;
      const along = (clock * 0.42 + index * 0.21) % 1;
      tower.pulse.visible = tower.has && !calm;
      tower.pulse.position.copy(tower.link.getPoint(along < 0.5 ? along * 2 : 2 - along * 2));
    });

    alive += ((lost ? 0 : 1) - alive) * eased(seconds, 3);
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
    composer.render();
    if (calm) {
      before = 0;
      return;
    }
    // On a slow computer, leave out the mirror, then the glow and the sharpness, and in the end all that moves by itself.
    // Anything else on the page, such as the video, needs the time more.
    // The first pictures always take long, and one hiccup says nothing.
    drawn += 1;
    slow = took > 0.045 && drawn > 4 ? slow + Math.min(took, 0.4) : Math.max(0, slow - 2 * took);
    if (slow > 1.5) {
      slow = 0;
      if (mirror.visible && took < 0.15) mirror.visible = false;
      else if (bloom.enabled) {
        mirror.visible = bloom.enabled = false;
        renderer.setPixelRatio((sharpness = Math.min(sharpness, 1)));
        resize();
        calm = took > 0.15;
      } else calm = true;
      dust.visible = !calm;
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
    look(where) {
      part = MathUtils.clamp(where, 0, SHOTS.length - 1);
      wake();
    },
    update({ list, flying }) {
      const before = towers.some(({ has }) => has);
      // In the story there is a moment before the first copy. Later, none means that the picture is gone.
      lost = withPicture && !list.some(({ copy }) => copy) && (before || lost) && !list.every(({ up }) => up);
      list.forEach(({ up, copy }, index) => {
        const tower = towers[index]!;
        const [x, z] = places[index]!;
        if (tower.up && !up) {
          burst(x, TALL * 0.6, z, 16);
          tower.light.color.copy(RED);
        }
        if (tower.has && !copy) burst(x, CARD, z, 14);
        if (!tower.up && up) {
          tower.fall = 0;
          tower.rise = calm ? 1 : 0;
        }
        if (!tower.has && copy) {
          tower.shown = calm ? 1 : 0.9;
          tower.arrived = flight?.to === index ? 1 : 0;
        }
        tower.up = up;
        tower.has = copy;
      });
      if (!flying) flight = null;
      else if (!flight) {
        const [from, to] = [flying.from, flying.to].map((at) => new Vector3(places[at]![0], CARD, places[at]![1]));
        const middle = from!.clone().add(to!).multiplyScalar(0.5);
        flight = { path: new QuadraticBezierCurve3(from, middle.setY(CARD + 1.1).setZ(1.9), to), time: 0, to: flying.to };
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
      for (const each of plates) each.dispose();
      specks.dispose();
      mirror.dispose();
      bloom.dispose();
      composer.dispose();
      surroundings.dispose();
      renderer.dispose();
    },
  };
}
