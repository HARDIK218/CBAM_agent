import { feature } from "topojson-client";
import type { Topology, GeometryCollection } from "topojson-specification";
import type { FeatureCollection, Geometry, Position } from "geojson";
import worldAtlas50m from "world-atlas/countries-50m.json";

export interface EarthTextureBundle {
  diffuseCanvas: HTMLCanvasElement;
  bumpCanvas: HTMLCanvasElement;
  cloudCanvas: HTMLCanvasElement;
}

// EU-27 + EEA (Norway, Iceland) + UK CBAM destination numeric ISO 3166-1 codes
const CBAM_EU_EEA_UK_IDS = new Set([
  "040", "056", "100", "191", "196", "203", "208", "233", "246", "250",
  "276", "300", "348", "372", "380", "428", "440", "442", "470", "528",
  "616", "620", "642", "703", "705", "724", "752",
  "578", "352", // Norway, Iceland (EEA)
  "826",        // United Kingdom
]);

const INDIA_ID = "356";

// Deterministic fast value noise for offline procedural terrain, bathymetry, and clouds
function hash2(x: number, y: number): number {
  const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453123;
  return n - Math.floor(n);
}

// Periodic noise in X so equirectangular seam at ±180° longitude wraps seamlessly
function smoothNoisePeriodic(x: number, y: number, periodX: number): number {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const xf = x - xi;
  const yf = y - yi;
  const u = xf * xf * (3 - 2 * xf);
  const v = yf * yf * (3 - 2 * yf);
  const x0 = ((xi % periodX) + periodX) % periodX;
  const x1 = (x0 + 1) % periodX;
  const a = hash2(x0, yi);
  const b = hash2(x1, yi);
  const c = hash2(x0, yi + 1);
  const d = hash2(x1, yi + 1);
  return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v;
}

function fbmPeriodic(lonNorm: number, latNorm: number, baseFreqX: number, octaves: number): number {
  let sum = 0;
  let amp = 0.5;
  let freqX = baseFreqX;
  let norm = 0;
  for (let o = 0; o < octaves; o++) {
    sum += amp * smoothNoisePeriodic(lonNorm * freqX, latNorm * (freqX * 0.5), freqX);
    norm += amp;
    amp *= 0.5;
    freqX *= 2;
  }
  return sum / norm;
}

function gaussian(dx: number, dy: number, sx: number, sy: number): number {
  return Math.exp(-((dx * dx) / (2 * sx * sx) + (dy * dy) / (2 * sy * sy)));
}

function clampByte(v: number): number {
  return v < 0 ? 0 : v > 255 ? 255 : Math.round(v);
}

function mix(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function traceGeometry(
  ctx: CanvasRenderingContext2D,
  geom: Geometry,
  width: number,
  height: number
) {
  const drawRing = (ring: Position[]) => {
    if (ring.length === 0) return;
    let prevLon = ring[0][0];
    ctx.moveTo(((prevLon + 180) / 360) * width, ((90 - ring[0][1]) / 180) * height);
    for (let i = 1; i < ring.length; i++) {
      const lon = ring[i][0];
      const lat = ring[i][1];
      const x = ((lon + 180) / 360) * width;
      const y = ((90 - lat) / 180) * height;
      // Avoid horizontal streaks across ±180° antimeridian
      if (Math.abs(lon - prevLon) > 180) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
      prevLon = lon;
    }
    ctx.closePath();
  };

  if (geom.type === "Polygon") {
    for (const ring of geom.coordinates) drawRing(ring);
  } else if (geom.type === "MultiPolygon") {
    for (const poly of geom.coordinates) {
      for (const ring of poly) drawRing(ring);
    }
  }
}

let cachedBundle: EarthTextureBundle | null = null;

/**
 * Generates high-resolution equirectangular diffuse, bump, and cloud maps once
 * from bundled Natural Earth 50m country polygons with a refined slate-blue
 * ocean, natural mineral biomes, and subtle CBAM emerald destination accents.
 */
export function getEarthTextures(): EarthTextureBundle {
  if (cachedBundle) return cachedBundle;

  // Must be exact Power-Of-Two (2048x1024) for WebGL1 REPEAT wrapping + mipmaps!
  const W = 2048;
  const H = 1024;

  const topo = worldAtlas50m as unknown as Topology<{ countries: GeometryCollection }>;
  const fc = feature(topo, topo.objects.countries) as FeatureCollection<Geometry>;

  // 1. Land mask + coastal shallow shelf halo
  const maskCanvas = document.createElement("canvas");
  maskCanvas.width = W;
  maskCanvas.height = H;
  const mCtx = maskCanvas.getContext("2d")!;
  mCtx.fillStyle = "#000000";
  mCtx.fillRect(0, 0, W, H);
  mCtx.fillStyle = "#FFFFFF";
  mCtx.beginPath();
  for (const f of fc.features) {
    traceGeometry(mCtx, f.geometry, W, H);
  }
  mCtx.fill("evenodd");

  // Shallow continental shelf glow (blurred mask used to shade bathymetry!)
  const shelfCanvas = document.createElement("canvas");
  shelfCanvas.width = W;
  shelfCanvas.height = H;
  const sCtx = shelfCanvas.getContext("2d")!;
  sCtx.fillStyle = "#000000";
  sCtx.fillRect(0, 0, W, H);
  sCtx.filter = "blur(10px)";
  sCtx.drawImage(maskCanvas, 0, 0);
  sCtx.filter = "blur(26px)";
  sCtx.globalAlpha = 0.55;
  sCtx.drawImage(maskCanvas, 0, 0);
  sCtx.filter = "none";
  sCtx.globalAlpha = 1;

  // CBAM EU/EEA/UK + India region mask canvas
  const accentCanvas = document.createElement("canvas");
  accentCanvas.width = W;
  accentCanvas.height = H;
  const aCtx = accentCanvas.getContext("2d")!;
  // Red channel = EU/EEA/UK, Green channel = India
  aCtx.fillStyle = "#000000";
  aCtx.fillRect(0, 0, W, H);
  aCtx.fillStyle = "#FF0000";
  aCtx.beginPath();
  for (const f of fc.features) {
    const id = String(f.id ?? "").padStart(3, "0");
    if (CBAM_EU_EEA_UK_IDS.has(id)) {
      traceGeometry(aCtx, f.geometry, W, H);
    }
  }
  aCtx.fill("evenodd");
  aCtx.fillStyle = "#00FF00";
  aCtx.beginPath();
  for (const f of fc.features) {
    const id = String(f.id ?? "").padStart(3, "0");
    if (id === INDIA_ID) {
      traceGeometry(aCtx, f.geometry, W, H);
    }
  }
  aCtx.fill("evenodd");

  const maskData = mCtx.getImageData(0, 0, W, H).data;
  const shelfData = sCtx.getImageData(0, 0, W, H).data;
  const accentData = aCtx.getImageData(0, 0, W, H).data;

  // 2. Build Diffuse (RGB + alpha=1 for land / 0 for ocean specular mask) & Bump maps
  const diffuseCanvas = document.createElement("canvas");
  diffuseCanvas.width = W;
  diffuseCanvas.height = H;
  const dCtx = diffuseCanvas.getContext("2d")!;
  const dImg = dCtx.createImageData(W, H);
  const dPx = dImg.data;

  const bumpCanvas = document.createElement("canvas");
  bumpCanvas.width = W;
  bumpCanvas.height = H;
  const bCtx = bumpCanvas.getContext("2d")!;
  const bImg = bCtx.createImageData(W, H);
  const bPx = bImg.data;

  const cloudCanvas = document.createElement("canvas");
  cloudCanvas.width = W;
  cloudCanvas.height = H;
  const cCtx = cloudCanvas.getContext("2d")!;
  const cImg = cCtx.createImageData(W, H);
  const cPx = cImg.data;

  for (let y = 0; y < H; y++) {
    const latNorm = y / H; // 0 = N pole, 1 = S pole
    const latDeg = 90 - latNorm * 180;
    const absLat = Math.abs(latDeg);

    for (let x = 0; x < W; x++) {
      const lonNorm = x / W;
      const lonDeg = lonNorm * 360 - 180;
      const i = (y * W + x) * 4;

      const isLand = maskData[i] > 110;
      const shelf = shelfData[i] / 255;

      // Multi-octave procedural noise (seamless across ±180°)
      const nMacro = fbmPeriodic(lonNorm, latNorm, 10, 4);
      const nDetail = fbmPeriodic(lonNorm + 0.17, latNorm + 0.31, 24, 3);

      if (!isLand) {
        // Ocean: calm Nordic slate-cerulean bathymetry matching CBAM Desk
        const latCool = Math.min(1, absLat / 78);
        const deepR = mix(22, 34, latCool) + (nMacro - 0.5) * 10;
        const deepG = mix(50, 68, latCool) + (nMacro - 0.5) * 14;
        const deepB = mix(76, 94, latCool) + (nMacro - 0.5) * 16;

        // Continental shelf turquoise-slate lift
        const shelfAmt = Math.pow(shelf, 1.35);
        const shelfR = 64;
        const shelfG = 122;
        const shelfB = 142;

        // Subtle mid-ocean ridge luminance
        const ridge = Math.max(0, nDetail - 0.55) * 18;

        // Subtle crisp geographic graticule etched softly into ocean (every 30 deg)
        const latMod = Math.abs(((latDeg + 90) % 30));
        const lonMod = Math.abs(((lonDeg + 180) % 30));
        const onGrat = latMod < 0.28 || latMod > 29.72 || lonMod < 0.28 || lonMod > 29.72;
        const gratBoost = onGrat ? 9 : 0;

        dPx[i] = clampByte(mix(deepR, shelfR, shelfAmt * 0.72) + ridge * 0.5 + gratBoost);
        dPx[i + 1] = clampByte(mix(deepG, shelfG, shelfAmt * 0.72) + ridge * 0.7 + gratBoost);
        dPx[i + 2] = clampByte(mix(deepB, shelfB, shelfAmt * 0.72) + ridge + gratBoost * 1.1);
        // Keep diffuse 100% opaque (alpha=255) so Canvas 2D never premultiplies ocean RGB!
        dPx[i + 3] = 255;

        // bumpCanvas: R = height, G = 0 (ocean specular mask), B = 0, A = 255
        bPx[i] = clampByte(10 + shelfAmt * 18 + nMacro * 8);
        bPx[i + 1] = 0;
        bPx[i + 2] = 0;
        bPx[i + 3] = 255;
      } else {
        // Natural mineral earth biome coloring
        // Real mountain bands (Himalayas/Tibet, Alps, Andes, Rockies, East Africa)
        const himalaya = gaussian(lonDeg - 86, latDeg - 32, 16, 6);
        const alps = gaussian(lonDeg - 10, latDeg - 46.5, 6, 2.2);
        const andes = gaussian(lonDeg + 70, latDeg + 18, 4.5, 22);
        const rockies = gaussian(lonDeg + 111, latDeg - 42, 7.5, 13);
        const ethiopia = gaussian(lonDeg - 39, latDeg - 9, 6, 6);
        const mountain = Math.min(1, himalaya * 1.15 + alps * 0.8 + andes * 0.85 + rockies * 0.65 + ethiopia * 0.6);

        // Arid deserts (Sahara, Arabia, Iran/Thar, Gobi, Outback, SW US)
        const sahara = gaussian(lonDeg - 12, latDeg - 23, 24, 9);
        const arabia = gaussian(lonDeg - 47, latDeg - 24, 12, 8);
        const thar = gaussian(lonDeg - 70, latDeg - 27, 6, 5);
        const gobi = gaussian(lonDeg - 96, latDeg - 42, 16, 6);
        const outback = gaussian(lonDeg - 134, latDeg + 25, 16, 8);
        const swUs = gaussian(lonDeg + 112, latDeg - 32, 8, 6);
        const arid = Math.min(1, (sahara + arabia * 0.95 + thar * 0.72 + gobi * 0.75 + outback * 0.9 + swUs * 0.55) * (0.78 + nMacro * 0.45));

        // Base temperate sage-mineral greens
        let r = mix(108, 138, nMacro);
        let g = mix(132, 158, nMacro);
        let b = mix(106, 128, nMacro);

        // Tropical forest richness near equator (Amazon, Congo, SE Asia)
        const trop = Math.max(0, 1 - absLat / 22) * (1 - arid);
        r = mix(r, 74 + nDetail * 24, trop * 0.65);
        g = mix(g, 110 + nDetail * 28, trop * 0.65);
        b = mix(b, 86 + nDetail * 18, trop * 0.5);

        // Boreal / high latitude cool stone-sage
        const boreal = Math.max(0, Math.min(1, (absLat - 48) / 20));
        r = mix(r, 124 + nMacro * 32, boreal * 0.65);
        g = mix(g, 140 + nMacro * 28, boreal * 0.65);
        b = mix(b, 134 + nMacro * 24, boreal * 0.65);

        // Blend desert warm sandstone/limestone
        r = mix(r, 194 + nDetail * 22, arid * 0.85);
        g = mix(g, 179 + nDetail * 18, arid * 0.85);
        b = mix(b, 149 + nDetail * 15, arid * 0.85);

        // Subtle mountain stone & snow ridges
        const mShade = mountain * (0.65 + nDetail * 0.55);
        r = mix(r, 186 + nDetail * 38, Math.min(1, mShade * 0.75));
        g = mix(g, 189 + nDetail * 34, Math.min(1, mShade * 0.75));
        b = mix(b, 190 + nDetail * 32, Math.min(1, mShade * 0.75));

        // Polar ice caps (Antarctica, Greenland, far Arctic)
        const iceThreshold = latDeg < -61 || (latDeg > 66 && lonDeg > -65 && lonDeg < -15);
        const iceMix = iceThreshold ? Math.min(1, (absLat - 59) / 14) : Math.max(0, (absLat - 72) / 12);
        r = mix(r, 224, iceMix * 0.88);
        g = mix(g, 232, iceMix * 0.88);
        b = mix(b, 236, iceMix * 0.88);

        // Subtle CBAM region thematic washes vs calm muted non-CBAM stone/olive
        const isEu = accentData[i] > 128;
        const isIndia = accentData[i + 1] > 128;
        if (isEu) {
          r = mix(r, 38, 0.34);
          g = mix(g, 164, 0.34);
          b = mix(b, 126, 0.32);
        } else if (isIndia) {
          r = mix(r, 24, 0.32);
          g = mix(g, 150, 0.32);
          b = mix(b, 110, 0.28);
        } else {
          // Slightly cool/desaturate non-CBAM land so EU/EEA/UK & India read clearly at a glance
          const luma = r * 0.299 + g * 0.587 + b * 0.114;
          r = mix(r, luma, 0.14);
          g = mix(g, luma, 0.14);
          b = mix(b, luma, 0.14);
        }

        // Fine surface grain for realistic matte terrain (alpha=255 opaque)
        const grain = (nDetail - 0.5) * 14;
        dPx[i] = clampByte(r + grain);
        dPx[i + 1] = clampByte(g + grain);
        dPx[i + 2] = clampByte(b + grain);
        dPx[i + 3] = 255;

        // bumpCanvas: R = terrain elevation, G = 255 (matte land mask), A = 255
        const hVal = 96 + nMacro * 50 + nDetail * 42 + mountain * 72;
        bPx[i] = clampByte(hVal);
        bPx[i + 1] = 255;
        bPx[i + 2] = 0;
        bPx[i + 3] = 255;
      }

      // Soft atmospheric drifting clouds (domain-warped fBM)
      const warp = fbmPeriodic(lonNorm + 0.4, latNorm + 0.2, 6, 3) * 0.14;
      const cRaw = fbmPeriodic(lonNorm + warp, latNorm * 1.15, 8, 4);
      const bandBoost =
        gaussian(latDeg - 5, 0, 180, 14) * 0.10 +
        gaussian(latDeg - 48, 0, 180, 15) * 0.08 +
        gaussian(latDeg + 46, 0, 180, 16) * 0.09;
      const cAlpha = Math.max(0, Math.min(1, (cRaw + bandBoost - 0.52) * 2.5));
      cPx[i] = 248;
      cPx[i + 1] = 251;
      cPx[i + 2] = 254;
      cPx[i + 3] = clampByte(cAlpha * cAlpha * 165);
    }
  }

  dCtx.putImageData(dImg, 0, 0);
  bCtx.putImageData(bImg, 0, 0);
  cCtx.putImageData(cImg, 0, 0);

  // 3. Draw ultra-crisp country borders & CBAM perimeter lines
  dCtx.save();
  dCtx.lineJoin = "round";
  dCtx.strokeStyle = "rgba(255, 255, 255, 0.24)";
  dCtx.lineWidth = 0.7;
  dCtx.beginPath();
  for (const f of fc.features) {
    traceGeometry(dCtx, f.geometry, W, H);
  }
  dCtx.stroke();

  // Crisp subtle EU/EEA/UK CBAM perimeter highlight
  dCtx.strokeStyle = "rgba(167, 243, 208, 0.72)";
  dCtx.lineWidth = 1.15;
  dCtx.beginPath();
  for (const f of fc.features) {
    const id = String(f.id ?? "").padStart(3, "0");
    if (CBAM_EU_EEA_UK_IDS.has(id)) {
      traceGeometry(dCtx, f.geometry, W, H);
    }
  }
  dCtx.stroke();

  // Crisp subtle India highlight rim
  dCtx.strokeStyle = "rgba(110, 231, 183, 0.75)";
  dCtx.lineWidth = 1.25;
  dCtx.beginPath();
  for (const f of fc.features) {
    const id = String(f.id ?? "").padStart(3, "0");
    if (id === INDIA_ID) {
      traceGeometry(dCtx, f.geometry, W, H);
    }
  }
  dCtx.stroke();
  dCtx.restore();

  cachedBundle = { diffuseCanvas, bumpCanvas, cloudCanvas };
  return cachedBundle;
}
