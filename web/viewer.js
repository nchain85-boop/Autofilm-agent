// Live white-model viewer: builds the same set/blocking/cameras in three.js.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

let current = null;

function mannequin(h, color) {
  const g = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color, roughness: 0.9 });
  const legs = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.14, h * 0.47, 10), mat);
  legs.position.y = h * 0.235;
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.21, 0.17, h * 0.33, 10), mat);
  body.position.y = h * 0.635;
  const head = new THREE.Mesh(new THREE.SphereGeometry(h * 0.075, 14, 10), mat);
  head.position.y = h * 0.89;
  const nose = new THREE.Mesh(new THREE.ConeGeometry(0.035, 0.09, 4), mat);
  nose.rotation.x = Math.PI / 2; nose.position.set(0, h * 0.88, 0.12);
  g.add(legs, body, head, nose);
  g.traverse((o) => { if (o.isMesh) o.castShadow = true; });
  return g;
}

const ease = (k) => k * k * (3 - 2 * k);

export function mountStage(el, stage) {
  if (current) current.dispose();
  const shots = stage.shots.shots;
  const W = el.clientWidth, H = el.clientHeight;
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setSize(W, H);
  renderer.shadowMap.enabled = true;
  el.innerHTML = "";
  el.appendChild(renderer.domElement);
  const ui = document.createElement("div");
  ui.className = "ui";
  ui.innerHTML = `<select>${shots.map((s) => `<option value="${s.id}">${s.id} · ${s.scene} · ${s.type} ${Math.round(s.lens_mm)}mm</option>`).join("")}</select>
    <button data-a="play">▶ shot camera</button><button data-a="free">orbit</button>`;
  el.appendChild(ui);
  const sel = ui.querySelector("select");

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xd8d9dc);
  const free = new THREE.PerspectiveCamera(45, W / H, 0.05, 200);
  const shotCam = new THREE.PerspectiveCamera(40, W / H, 0.05, 200);
  const controls = new OrbitControls(free, renderer.domElement);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x888888, 1.4));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.castShadow = true; sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -12, right: 12, top: 12, bottom: -12 });
  scene.add(sun);
  const setGroup = new THREE.Group();
  scene.add(setGroup);
  let chars = {};
  let frustum = null;
  let mode = "free", t0 = 0, playing = null;

  function build(sceneId) {
    setGroup.clear(); chars = {};
    const lay = stage.design.layouts.find((l) => l.scene === sceneId);
    const loc = stage.design.locations.find((l) => l.id === lay.location);
    const [w, d] = loc.size;
    const grey = new THREE.MeshStandardMaterial({ color: 0xcfcfcf, roughness: 1 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(loc.interior ? w : 60, loc.interior ? d : 60), grey);
    floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true;
    setGroup.add(floor);
    const grid = new THREE.GridHelper(Math.max(w, d), Math.max(w, d), 0x999999, 0xbbbbbb);
    grid.position.y = 0.002; setGroup.add(grid);
    if (loc.interior) {
      const wm = new THREE.MeshStandardMaterial({ color: 0xe2e2e2, side: THREE.DoubleSide });
      const h = loc.wall_height;
      const back = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wm); back.position.set(0, h / 2, -d / 2);
      const left = new THREE.Mesh(new THREE.PlaneGeometry(d, h), wm); left.rotation.y = Math.PI / 2; left.position.set(-w / 2, h / 2, 0);
      const right = left.clone(); right.position.x = w / 2;
      [back, left, right].forEach((m) => { m.receiveShadow = true; setGroup.add(m); });
    }
    for (const p of loc.props) {
      const [bw, bh, bd] = p.size;
      const m = new THREE.Mesh(new THREE.BoxGeometry(bw, bh, bd), grey);
      m.position.set(p.pos[0], p.pos[1] + bh / 2, p.pos[2]);
      m.rotation.y = (p.rot * Math.PI) / 180;
      m.castShadow = m.receiveShadow = true;
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), new THREE.LineBasicMaterial({ color: 0x555555 }));
      m.add(edges);
      setGroup.add(m);
    }
    const lit = stage.lighting.scenes.find((l) => l.scene === sceneId);
    sun.position.set(-lit.key_dir[0] * 10, -lit.key_dir[1] * 10, -lit.key_dir[2] * 10);
    for (const mk of lay.marks) {
      const c = stage.design.characters.find((x) => x.id === mk.character);
      const g = mannequin(c.height, 0xeeeeee);
      g.userData = { mark: mk };
      setGroup.add(g);
      chars[mk.character] = g;
    }
    placeChars(99);
    free.position.set(0, 4, d / 2 + 6);
    controls.target.set(0, 1, 0);
    controls.update();
  }

  function placeChars(t) {
    for (const g of Object.values(chars)) {
      const m = g.userData.mark;
      let p = m.start;
      let yaw = m.facing;
      if (m.end) {
        const k = ease(Math.min(1, Math.max(0, t / 4)));
        p = m.start.map((v, i) => v + (m.end[i] - v) * k);
        if (t < 4) yaw = (Math.atan2(m.end[0] - m.start[0], m.end[2] - m.start[2]) * 180) / Math.PI;
      }
      g.position.set(p[0], 0, p[2]);
      g.rotation.y = (yaw * Math.PI) / 180;
    }
  }

  function shotAt(shot, k) {
    const e = ease(k);
    const lerp = (a, b) => a.map((v, i) => v + (b[i] - v) * e);
    const c = lerp(shot.cam_start, shot.cam_end), l = lerp(shot.look_start, shot.look_end);
    shotCam.position.set(...c);
    shotCam.lookAt(...l);
    const hfov = 2 * Math.atan(36 / (2 * shot.lens_mm));
    shotCam.fov = (2 * Math.atan(Math.tan(hfov / 2) / shotCam.aspect) * 180) / Math.PI;
    shotCam.updateProjectionMatrix();
  }

  function showShot(id) {
    const shot = shots.find((s) => s.id === id);
    build(shot.scene);
    shotAt(shot, 0);
    if (frustum) scene.remove(frustum);
    frustum = new THREE.CameraHelper(shotCam);
    scene.add(frustum);
    return shot;
  }

  sel.onchange = () => { showShot(sel.value); mode = "free"; };
  ui.onclick = (e) => {
    const a = e.target.dataset.a;
    if (a === "play") { playing = showShot(sel.value); mode = "shot"; t0 = performance.now(); }
    if (a === "free") { mode = "free"; playing = null; }
  };
  showShot(shots[0].id);

  let raf;
  const sceneT0 = {};
  let acc = {};
  for (const s of shots) { sceneT0[s.id] = acc[s.scene] || 0; acc[s.scene] = (acc[s.scene] || 0) + s.duration_s; }
  function loop() {
    raf = requestAnimationFrame(loop);
    if (mode === "shot" && playing) {
      const el = (performance.now() - t0) / 1000;
      const k = Math.min(1, el / playing.duration_s);
      shotAt(playing, k);
      placeChars(sceneT0[playing.id] + el);
      frustum.visible = false;
      renderer.render(scene, shotCam);
      if (k >= 1) { mode = "free"; frustum.visible = true; }
    } else {
      if (frustum) { frustum.visible = true; frustum.update(); }
      controls.update();
      renderer.render(scene, free);
    }
  }
  loop();
  current = { dispose() { cancelAnimationFrame(raf); renderer.dispose(); } };
}
