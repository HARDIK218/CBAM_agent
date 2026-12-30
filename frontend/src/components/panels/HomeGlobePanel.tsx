import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import { api } from "@/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getEarthTextures } from "@/data/earthTextureGenerator";
import {
  EU_DEST_COORDS,
  EU_HUBS,
  GLOBAL_CBAM_CORRIDORS,
  INDIA_PUNE_ORIGIN,
  type GlobalCorridor,
  type LonLat,
} from "@/data/worldLandPolygons";
import { countryName, formatEur, formatNum, shortProductName } from "@/lib/utils";
import type { OverviewResponse } from "@/types";

interface Props {
  overview: OverviewResponse;
  onOpenSummary: (runId?: string) => void;
}

interface LiveRouteCard {
  id: string;
  runId: string;
  buyerName: string;
  countryCode: string;
  product: string;
  tonnes: number;
  savingsEur: number;
  exempt: boolean;
}

function toCartesian(lonDeg: number, latDeg: number): [number, number, number] {
  const lon = (lonDeg * Math.PI) / 180;
  const lat = (latDeg * Math.PI) / 180;
  const cosLat = Math.cos(lat);
  return [cosLat * Math.sin(lon), Math.sin(lat), cosLat * Math.cos(lon)];
}

function slerpVec(
  a: [number, number, number],
  b: [number, number, number],
  t: number
): [number, number, number] {
  const dot = Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]));
  const omega = Math.acos(dot);
  if (omega < 0.0001) return a;
  const sinOmega = Math.sin(omega);
  const wA = Math.sin((1 - t) * omega) / sinOmega;
  const wB = Math.sin(t * omega) / sinOmega;
  return [a[0] * wA + b[0] * wB, a[1] * wA + b[1] * wB, a[2] * wA + b[2] * wB];
}

function projectPoint(
  v: [number, number, number],
  rotLon: number,
  rotLat: number,
  radius: number,
  cx: number,
  cy: number,
  alt = 1
): { x: number; y: number; z: number } {
  const cosY = Math.cos(rotLon);
  const sinY = Math.sin(rotLon);
  const x1 = v[0] * cosY - v[2] * sinY;
  const z1 = v[0] * sinY + v[2] * cosY;
  const y1 = v[1];

  const cosX = Math.cos(rotLat);
  const sinX = Math.sin(rotLat);
  const y2 = y1 * cosX - z1 * sinX;
  const z2 = y1 * sinX + z1 * cosX;

  return {
    x: cx + x1 * radius * alt,
    y: cy - y2 * radius * alt,
    z: z2,
  };
}

function drawPillLabel(
  ctx: CanvasRenderingContext2D,
  text: string,
  anchorX: number,
  anchorY: number,
  textColor: string,
  borderColor: string,
  placed: Array<{ x: number; y: number; w: number; h: number }>,
  opts?: { bold?: boolean; offsetX?: number; offsetY?: number; force?: boolean; dotColor?: string }
) {
  ctx.font = `${opts?.bold ? "600" : "500"} 10.5px Inter, sans-serif`;
  const hasDot = Boolean(opts?.dotColor);
  const padX = 7;
  const dotSpace = hasDot ? 10 : 0;
  const h = 20;
  const w = Math.ceil(ctx.measureText(text).width) + padX * 2 + dotSpace;
  const x = anchorX + (opts?.offsetX ?? 10);
  const y = anchorY - h / 2 + (opts?.offsetY ?? 0);

  if (!opts?.force) {
    const pad = 4;
    for (const r of placed) {
      if (x < r.x + r.w + pad && x + w + pad > r.x && y < r.y + r.h + pad && y + h + pad > r.y) {
        return false;
      }
    }
  }

  placed.push({ x, y, w, h });
  ctx.save();
  ctx.shadowColor = "rgba(15, 23, 42, 0.14)";
  ctx.shadowBlur = 8;
  ctx.shadowOffsetY = 2;
  ctx.fillStyle = "rgba(255, 255, 255, 0.96)";
  ctx.strokeStyle = borderColor;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, 6);
  ctx.fill();
  ctx.shadowColor = "transparent";
  ctx.stroke();

  if (opts?.dotColor) {
    ctx.fillStyle = opts.dotColor;
    ctx.beginPath();
    ctx.arc(x + padX + 2.5, y + h / 2, 2.5, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.fillStyle = textColor;
  ctx.textBaseline = "middle";
  ctx.fillText(text, x + padX + dotSpace, y + h / 2 + 0.5);
  ctx.restore();
  return true;
}

const VERT_SHADER = `
attribute vec2 a_pos;
void main() {
  gl_Position = vec4(a_pos, 0.0, 1.0);
}
`;

// Realistic ray-sphere Earth shader with bathymetry, bump relief, ocean specular glint,
// subtle drifting cloud layer, and crisp daytime Rayleigh atmospheric limb glow.
const FRAG_SHADER = `
precision highp float;

uniform vec2 u_resolution;
uniform float u_radius;
uniform float u_rotLon;
uniform float u_rotLat;
uniform float u_cloudShift;
uniform sampler2D u_diffuse;
uniform sampler2D u_bump;
uniform sampler2D u_clouds;

const float PI = 3.14159265359;

vec3 toWorld(vec3 viewDir) {
  float cosX = cos(u_rotLat);
  float sinX = sin(u_rotLat);
  float x1 = viewDir.x;
  float y1 = viewDir.y * cosX + viewDir.z * sinX;
  float z1 = -viewDir.y * sinX + viewDir.z * cosX;

  float cosY = cos(u_rotLon);
  float sinY = sin(u_rotLon);
  return vec3(
    x1 * cosY + z1 * sinY,
    y1,
    -x1 * sinY + z1 * cosY
  );
}

vec2 sphereUV(vec3 p) {
  float lon = atan(p.x, p.z);
  float lat = asin(clamp(p.y, -1.0, 1.0));
  return vec2(lon / (2.0 * PI) + 0.5, 0.5 - lat / PI);
}

void main() {
  vec2 center = u_resolution * 0.5;
  vec2 delta = (gl_FragCoord.xy - center) / u_radius;
  float r2 = dot(delta, delta);
  float r = sqrt(r2);

  // Subtle sun direction from upper-left front for crisp sculptural volume
  vec3 sunDir = normalize(vec3(-0.48, 0.42, 0.77));

  // Soft pale slate-sky atmospheric halo (refined editorial light-mode integration, zero neon)
  if (r > 1.0) {
    float edge = clamp((r - 1.0) / 0.075, 0.0, 1.0);
    float glow = pow(1.0 - edge, 3.2) * 0.22;
    vec3 haloCol = mix(vec3(0.56, 0.68, 0.78), vec3(0.76, 0.84, 0.89), clamp(0.5 + delta.y * 0.5, 0.0, 1.0));
    gl_FragColor = vec4(haloCol * glow, glow);
    return;
  }

  float nz = sqrt(max(0.0, 1.0 - r2));
  vec3 viewNormal = vec3(delta.x, delta.y, nz);
  vec3 worldPos = toWorld(viewNormal);
  vec2 uv = sphereUV(worldPos);

  // Surface albedo (opaque RGB) + land mask stored in bump.g (1.0 = matte land, 0.0 = ocean)
  vec3 albedo = texture2D(u_diffuse, uv).rgb;
  vec4 bumpSample = texture2D(u_bump, uv);
  float isLand = smoothstep(0.35, 0.65, bumpSample.g);

  // Finite-difference bump normal perturbation for realistic terrain relief
  vec2 texel = vec2(1.0 / 2048.0, 1.0 / 1024.0);
  float hC = bumpSample.r;
  float hE = texture2D(u_bump, vec2(fract(uv.x + texel.x), uv.y)).r;
  float hN = texture2D(u_bump, vec2(uv.x, clamp(uv.y - texel.y, 0.0, 1.0))).r;
  float bumpStrength = isLand * 2.8;

  // World-space tangent frame (east & north)
  vec3 east = normalize(vec3(worldPos.z, 0.0, -worldPos.x) + vec3(0.0001, 0.0, 0.0));
  vec3 north = normalize(cross(worldPos, east));
  vec3 bumpedWorld = normalize(worldPos - (hE - hC) * bumpStrength * east - (hN - hC) * bumpStrength * north);

  // Rotate perturbed normal back into view space for lighting
  float cosY = cos(u_rotLon);
  float sinY = sin(u_rotLon);
  float nx1 = bumpedWorld.x * cosY - bumpedWorld.z * sinY;
  float nz1 = bumpedWorld.x * sinY + bumpedWorld.z * cosY;
  float cosX = cos(u_rotLat);
  float sinX = sin(u_rotLat);
  vec3 litNormal = normalize(vec3(
    nx1,
    bumpedWorld.y * cosX - nz1 * sinX,
    bumpedWorld.y * sinX + nz1 * cosX
  ));

  // Wrap-diffuse sun lighting + sunlit studio bounce (keeps South Atlantic slate-blue, never near-black)
  float ndl = dot(litNormal, sunDir);
  float diffuseLight = clamp((ndl + 0.42) / 1.42, 0.0, 1.0);
  float smoothLight = mix(0.56, 1.08, pow(diffuseLight, 0.90));

  // Soft warm sunlit tone vs crisp cool slate ambient fill
  vec3 lightTint = mix(vec3(0.81, 0.88, 0.96), vec3(1.03, 1.01, 0.98), diffuseLight);
  vec3 color = albedo * smoothLight * lightTint;

  // Subtle realistic Blinn-Phong ocean specular glint (strictly ocean only!)
  vec3 halfVec = normalize(sunDir + vec3(0.0, 0.0, 1.0));
  float spec = pow(max(dot(viewNormal, halfVec), 0.0), 38.0) * (1.0 - isLand);
  color += vec3(0.86, 0.94, 0.99) * spec * 0.28;

  // Drifting soft cloud layer (whisper stronger over oceans, keeps inland borders crisp)
  vec2 cloudUV = vec2(fract(uv.x - u_cloudShift), uv.y);
  vec4 cloudSample = texture2D(u_clouds, cloudUV);
  float cloudLit = mix(0.68, 1.06, diffuseLight);
  float cloudMix = mix(0.46, 0.30, isLand);
  color = mix(color, vec3(0.97, 0.99, 1.0) * cloudLit, cloudSample.a * cloudMix);

  // Inner atmospheric Fresnel scatter (restrained slate-sky curvature rim)
  float fresnel = pow(1.0 - nz, 3.6);
  vec3 rimColor = mix(vec3(0.62, 0.75, 0.84), vec3(0.80, 0.89, 0.92), clamp(0.4 + ndl * 0.6, 0.0, 1.0));
  color = mix(color, rimColor, fresnel * 0.36);

  // Crisp anti-aliased sphere edge
  float edgeWidth = 1.6 / u_radius;
  float alpha = 1.0 - smoothstep(1.0 - edgeWidth, 1.0, r);
  gl_FragColor = vec4(color, alpha);
}
`;

function compileShader(gl: WebGLRenderingContext, type: number, src: string): WebGLShader {
  const shader = gl.createShader(type)!;
  gl.shaderSource(shader, src);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const info = gl.getShaderInfoLog(shader);
    gl.deleteShader(shader);
    throw new Error(`Globe shader compile error: ${info}`);
  }
  return shader;
}

function createTexture(
  gl: WebGLRenderingContext,
  source: HTMLCanvasElement
): WebGLTexture {
  const tex = gl.createTexture()!;
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
  gl.generateMipmap(gl.TEXTURE_2D);
  return tex;
}

export function HomeGlobePanel({ overview, onOpenSummary }: Props) {
  const glCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const overlayRef = useRef<HTMLCanvasElement | null>(null);
  const [filterMode, setFilterMode] = useState<"all" | "mine">("all");
  const [liveRoutes, setLiveRoutes] = useState<LiveRouteCard[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);

  // Camera state stored in refs for silky 60fps rendering without per-frame React re-renders
  const baseLon = 0.72; // Centered at ~41°E between Europe (10°E) and India (74°E)
  const rotLonRef = useRef<number>(baseLon);
  const rotLatRef = useRef<number>(0.48); // ~27.5°N framing EU, India, Middle East, and Africa
  const targetRotLonRef = useRef<number | null>(null);
  const userDraggedRef = useRef<boolean>(false);
  const velLonRef = useRef<number>(0);
  const dragRef = useRef<{ active: boolean; lastX: number; lastY: number }>({
    active: false,
    lastX: 0,
    lastY: 0,
  });
  const filterRef = useRef<"all" | "mine">("all");
  const activeIdRef = useRef<string | null>(null);

  filterRef.current = filterMode;
  activeIdRef.current = activeId;

  // Load real buyer shipments from active runs
  useEffect(() => {
    let mounted = true;
    Promise.all(overview.runs.map((r) => api.getRunDetail(r.id)))
      .then((details) => {
        if (!mounted) return;
        const rows: LiveRouteCard[] = [];
        for (const d of details) {
          for (const sh of d.shipments) {
            rows.push({
              id: `live-${sh.id}`,
              runId: d.summary.id,
              buyerName: sh.buyer_name,
              countryCode: sh.buyer_country,
              product: shortProductName(sh.cn_code),
              tonnes: Number(sh.quantity_tonnes),
              savingsEur: Number(sh.allocated_savings_eur),
              exempt: sh.de_minimis_exempt,
            });
          }
        }
        setLiveRoutes(rows);
      })
      .catch(() => {
        // fail quietly on preview
      });
    return () => {
      mounted = false;
    };
  }, [overview.runs]);

  const liveRoutesRef = useRef<LiveRouteCard[]>(liveRoutes);
  liveRoutesRef.current = liveRoutes;

  const exemptTonnes = useMemo(
    () => liveRoutes.filter((r) => r.exempt).reduce((s, r) => s + r.tonnes, 0),
    [liveRoutes]
  );

  // Merge live India -> EU shipments with global benchmark flows
  const corridors = useMemo<GlobalCorridor[]>(() => {
    const liveCorridors: GlobalCorridor[] = liveRoutes.map((lr, idx) => {
      const destMeta = EU_DEST_COORDS[lr.countryCode] ?? EU_DEST_COORDS.DE;
      return {
        id: lr.id,
        originName: "Pune",
        originCountry: "India",
        origin: INDIA_PUNE_ORIGIN,
        destName: destMeta.name,
        destCountry: lr.countryCode,
        dest: destMeta.coord,
        sector: lr.product,
        tonnesLabel: `${formatNum(lr.tonnes, 0)} t`,
        isLivePortfolio: true,
        speed: 0.22 + (idx % 3) * 0.03,
        phase: (idx * 0.27) % 1,
      };
    });
    return [...GLOBAL_CBAM_CORRIDORS, ...liveCorridors];
  }, [liveRoutes]);

  const corridorsRef = useRef<GlobalCorridor[]>(corridors);
  corridorsRef.current = corridors;

  // Main 60fps WebGL realistic Earth + synced 2D Retina overlay loop
  useEffect(() => {
    const glCanvas = glCanvasRef.current;
    const overlayCanvas = overlayRef.current;
    if (!glCanvas || !overlayCanvas) return;
    const oCtx = overlayCanvas.getContext("2d");
    if (!oCtx) return;

    const textures = getEarthTextures();

    // Attempt WebGL initialization (gracefully degrades to textured 2D sphere if unavailable)
    let gl: WebGLRenderingContext | null = null;
    let glUniforms: {
      res: WebGLUniformLocation | null;
      radius: WebGLUniformLocation | null;
      rotLon: WebGLUniformLocation | null;
      rotLat: WebGLUniformLocation | null;
      cloudShift: WebGLUniformLocation | null;
      diffuse: WebGLUniformLocation | null;
      bump: WebGLUniformLocation | null;
      clouds: WebGLUniformLocation | null;
    } | null = null;
    let glProgram: WebGLProgram | null = null;
    let glTextures: WebGLTexture[] = [];

    try {
      gl = glCanvas.getContext("webgl", {
        alpha: true,
        antialias: true,
        premultipliedAlpha: true,
      });
      if (gl) {
        const vs = compileShader(gl, gl.VERTEX_SHADER, VERT_SHADER);
        const fs = compileShader(gl, gl.FRAGMENT_SHADER, FRAG_SHADER);
        glProgram = gl.createProgram()!;
        gl.attachShader(glProgram, vs);
        gl.attachShader(glProgram, fs);
        gl.linkProgram(glProgram);
        if (!gl.getProgramParameter(glProgram, gl.LINK_STATUS)) {
          throw new Error(gl.getProgramInfoLog(glProgram) || "link error");
        }
        gl.useProgram(glProgram);

        const buf = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, buf);
        gl.bufferData(
          gl.ARRAY_BUFFER,
          new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]),
          gl.STATIC_DRAW
        );
        const posLoc = gl.getAttribLocation(glProgram, "a_pos");
        gl.enableVertexAttribArray(posLoc);
        gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);

        const tDiff = createTexture(gl, textures.diffuseCanvas);
        const tBump = createTexture(gl, textures.bumpCanvas);
        const tCloud = createTexture(gl, textures.cloudCanvas);
        glTextures = [tDiff, tBump, tCloud];

        glUniforms = {
          res: gl.getUniformLocation(glProgram, "u_resolution"),
          radius: gl.getUniformLocation(glProgram, "u_radius"),
          rotLon: gl.getUniformLocation(glProgram, "u_rotLon"),
          rotLat: gl.getUniformLocation(glProgram, "u_rotLat"),
          cloudShift: gl.getUniformLocation(glProgram, "u_cloudShift"),
          diffuse: gl.getUniformLocation(glProgram, "u_diffuse"),
          bump: gl.getUniformLocation(glProgram, "u_bump"),
          clouds: gl.getUniformLocation(glProgram, "u_clouds"),
        };

        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, tDiff);
        gl.uniform1i(glUniforms.diffuse, 0);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, tBump);
        gl.uniform1i(glUniforms.bump, 1);
        gl.activeTexture(gl.TEXTURE2);
        gl.bindTexture(gl.TEXTURE_2D, tCloud);
        gl.uniform1i(glUniforms.clouds, 2);
      }
    } catch {
      gl = null;
      glUniforms = null;
    }

    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    let rafId = 0;
    let lastTs = performance.now();
    let elapsed = 0;

    const draw = (now: number) => {
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;
      elapsed += prefersReduced ? 0 : dt;

      const rect = overlayCanvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const targetW = Math.max(1, Math.round(rect.width * dpr));
      const targetH = Math.max(1, Math.round(rect.height * dpr));

      if (glCanvas.width !== targetW || glCanvas.height !== targetH) {
        glCanvas.width = targetW;
        glCanvas.height = targetH;
      }
      if (overlayCanvas.width !== targetW || overlayCanvas.height !== targetH) {
        overlayCanvas.width = targetW;
        overlayCanvas.height = targetH;
      }

      // Smooth focus lerp on hover/toggle; calm ±14° sway when idle; free coast after drag
      if (!dragRef.current.active && !prefersReduced) {
        if (targetRotLonRef.current !== null) {
          let diff = (targetRotLonRef.current - rotLonRef.current) % (Math.PI * 2);
          if (diff > Math.PI) diff -= Math.PI * 2;
          if (diff < -Math.PI) diff += Math.PI * 2;
          rotLonRef.current += diff * Math.min(1, dt * 4.5);
          velLonRef.current = 0;
          if (Math.abs(diff) < 0.004 && activeIdRef.current === null) {
            targetRotLonRef.current = null;
          }
        } else if (userDraggedRef.current) {
          rotLonRef.current += velLonRef.current;
          velLonRef.current *= 0.9;
        } else {
          rotLonRef.current = baseLon + Math.sin(elapsed * 0.19) * 0.24;
        }
      }

      const w = rect.width;
      const h = rect.height;
      const cx = w / 2;
      const cy = h / 2;
      const radius = Math.min(w, h) * 0.425;
      const rLon = rotLonRef.current;
      const rLat = rotLatRef.current;

      // 1. Render WebGL realistic Earth sphere
      if (gl && glUniforms && glProgram) {
        gl.viewport(0, 0, targetW, targetH);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.useProgram(glProgram);
        gl.uniform2f(glUniforms.res, targetW, targetH);
        gl.uniform1f(glUniforms.radius, radius * dpr);
        gl.uniform1f(glUniforms.rotLon, rLon);
        gl.uniform1f(glUniforms.rotLat, rLat);
        gl.uniform1f(glUniforms.cloudShift, (elapsed * 0.0042) % 1);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }

      // 2. Render crisp 2D Retina overlay: contact shadow, arcs, pulses, beacons & pill labels
      oCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      oCtx.clearRect(0, 0, w, h);

      // Soft studio fallback sphere if WebGL is unavailable
      if (!gl) {
        const g = oCtx.createRadialGradient(
          cx - radius * 0.3,
          cy - radius * 0.3,
          radius * 0.1,
          cx,
          cy,
          radius
        );
        g.addColorStop(0, "#3D6D84");
        g.addColorStop(1, "#1B374D");
        oCtx.fillStyle = g;
        oCtx.beginPath();
        oCtx.arc(cx, cy, radius, 0, Math.PI * 2);
        oCtx.fill();
      }

      // Great-circle animated shipping corridors
      const list = corridorsRef.current;
      const mode = filterRef.current;
      const selId = activeIdRef.current;
      const hasFocus = selId !== null;
      let focusedCorridor: GlobalCorridor | null = null;

      for (const c of list) {
        if (mode === "mine" && !c.isLivePortfolio) continue;
        const isHighlighted = selId === c.id;
        if (isHighlighted) focusedCorridor = c;
        const dimmed = hasFocus && !isHighlighted;
        const vA = toCartesian(c.origin[0], c.origin[1]);
        const vB = toCartesian(c.dest[0], c.dest[1]);
        const dotAB = Math.max(-1, Math.min(1, vA[0] * vB[0] + vA[1] * vB[1] + vA[2] * vB[2]));
        const angle = Math.acos(dotAB);
        const arcPeak = 0.045 + Math.min(0.115, angle * 0.075);

        const steps = 46;

        // Subtle grounded shadow directly beneath active India -> EU arcs for true 3D lift
        if (c.isLivePortfolio && !dimmed) {
          for (let s = 0; s < steps; s++) {
            const t0 = s / steps;
            const t1 = (s + 1) / steps;
            const p0 = projectPoint(slerpVec(vA, vB, t0), rLon, rLat, radius, cx, cy, 1);
            const p1 = projectPoint(slerpVec(vA, vB, t1), rLon, rLat, radius, cx, cy, 1);
            const zMin = Math.min(p0.z, p1.z);
            if (zMin <= 0.04) continue;
            const fade = Math.min(1, zMin / 0.25);
            oCtx.strokeStyle = `rgba(9, 24, 38, ${(0.24 * fade).toFixed(3)})`;
            oCtx.lineWidth = isHighlighted ? 4 : 2.5;
            oCtx.beginPath();
            oCtx.moveTo(p0.x, p0.y);
            oCtx.lineTo(p1.x, p1.y);
            oCtx.stroke();
          }
        }

        // Elevated arc curve
        for (let s = 0; s < steps; s++) {
          const t0 = s / steps;
          const t1 = (s + 1) / steps;
          const p0 = projectPoint(
            slerpVec(vA, vB, t0),
            rLon,
            rLat,
            radius,
            cx,
            cy,
            1 + Math.sin(Math.PI * t0) * arcPeak
          );
          const p1 = projectPoint(
            slerpVec(vA, vB, t1),
            rLon,
            rLat,
            radius,
            cx,
            cy,
            1 + Math.sin(Math.PI * t1) * arcPeak
          );
          const zMin = Math.min(p0.z, p1.z);
          if (zMin <= 0.02) continue;
          const limbFade = Math.min(1, zMin / 0.22);

          if (c.isLivePortfolio) {
            const baseA = isHighlighted ? 0.98 : dimmed ? 0.16 : 0.72;
            oCtx.strokeStyle = isHighlighted
              ? `rgba(110, 231, 183, ${(baseA * limbFade).toFixed(3)})`
              : `rgba(52, 211, 153, ${(baseA * limbFade).toFixed(3)})`;
            oCtx.lineWidth = isHighlighted ? 2.6 : dimmed ? 1 : 1.65;
          } else {
            // Burnished amber-ochre global CBAM flows stay crisp over both oceans and deserts
            const baseA = dimmed ? 0.08 : 0.56;
            oCtx.strokeStyle = `rgba(217, 158, 60, ${(baseA * limbFade).toFixed(3)})`;
            oCtx.lineWidth = 1.15;
          }
          oCtx.beginPath();
          oCtx.moveTo(p0.x, p0.y);
          oCtx.lineTo(p1.x, p1.y);
          oCtx.stroke();
        }

        // Animated shipment comet pulse + glowing leading head
        if (!dimmed) {
          const headT = (elapsed * c.speed + c.phase) % 1;
          const tailLen = c.isLivePortfolio ? 0.20 : 0.12;
          oCtx.beginPath();
          let pulseOpen = false;
          let minPulseZ = 1;
          let headPx: { x: number; y: number; z: number } | null = null;
          for (let s = 0; s <= 14; s++) {
            const t = Math.max(0, headT - tailLen * (1 - s / 14));
            if (t > headT) continue;
            const v = slerpVec(vA, vB, t);
            const alt = 1 + Math.sin(Math.PI * t) * arcPeak;
            const p = projectPoint(v, rLon, rLat, radius, cx, cy, alt);
            if (p.z > 0.04) {
              minPulseZ = Math.min(minPulseZ, p.z);
              headPx = p;
              if (!pulseOpen) {
                oCtx.moveTo(p.x, p.y);
                pulseOpen = true;
              } else {
                oCtx.lineTo(p.x, p.y);
              }
            } else {
              pulseOpen = false;
            }
          }
          if (pulseOpen) {
            const fade = Math.min(1, minPulseZ / 0.24);
            oCtx.strokeStyle = c.isLivePortfolio
              ? `rgba(167, 243, 208, ${(0.95 * fade).toFixed(3)})`
              : `rgba(245, 198, 102, ${(0.88 * fade).toFixed(3)})`;
            oCtx.lineWidth = isHighlighted ? 3.2 : c.isLivePortfolio ? 2.4 : 1.45;
            oCtx.lineCap = "round";
            oCtx.stroke();

            if (headPx && c.isLivePortfolio) {
              oCtx.fillStyle = `rgba(236, 253, 245, ${fade.toFixed(3)})`;
              oCtx.beginPath();
              oCtx.arc(headPx.x, headPx.y, isHighlighted ? 3 : 2.1, 0, Math.PI * 2);
              oCtx.fill();
            }
          }
        }

        // Origin beacon
        const pOrig = projectPoint(vA, rLon, rLat, radius, cx, cy);
        if (pOrig.z > 0.04) {
          oCtx.fillStyle = c.isLivePortfolio ? "#34D399" : "rgba(253, 230, 138, 0.72)";
          oCtx.beginPath();
          oCtx.arc(pOrig.x, pOrig.y, c.isLivePortfolio ? 4.2 : 2.1, 0, Math.PI * 2);
          oCtx.fill();
          if (c.isLivePortfolio && !dimmed) {
            oCtx.strokeStyle = "#FFFFFF";
            oCtx.lineWidth = 1.4;
            oCtx.stroke();
            oCtx.strokeStyle = "rgba(110, 231, 183, 0.42)";
            oCtx.lineWidth = 2.5;
            oCtx.beginPath();
            oCtx.arc(pOrig.x, pOrig.y, 6.5 + Math.sin(elapsed * 2.4) * 2.4, 0, Math.PI * 2);
            oCtx.stroke();
          }
        }
      }

      // EU/UK Destination hub markers
      const activeCountries = new Set(liveRoutesRef.current.map((r) => r.countryCode));
      const visibleHubs = EU_HUBS.filter((hub) =>
        mode === "mine" ? activeCountries.has(hub.code) : true
      );

      for (const hub of visibleHubs) {
        const p = projectPoint(toCartesian(hub.coord[0], hub.coord[1]), rLon, rLat, radius, cx, cy);
        if (p.z <= 0.04) continue;
        const isFocusedDest = focusedCorridor?.destCountry === hub.code;
        oCtx.fillStyle = isFocusedDest ? "#34D399" : "#FFFFFF";
        oCtx.beginPath();
        oCtx.arc(p.x, p.y, isFocusedDest ? 4.6 : 2.9, 0, Math.PI * 2);
        oCtx.fill();
        oCtx.strokeStyle = isFocusedDest ? "#064E3B" : "#0F172A";
        oCtx.lineWidth = 1.4;
        oCtx.stroke();
      }

      // Collision-suppressed frosted white pill labels
      const placedLabels: Array<{ x: number; y: number; w: number; h: number }> = [];

      const pPune = projectPoint(
        toCartesian(INDIA_PUNE_ORIGIN[0], INDIA_PUNE_ORIGIN[1]),
        rLon,
        rLat,
        radius,
        cx,
        cy
      );
      if (pPune.z > 0.18) {
        drawPillLabel(
          oCtx,
          "Pune (INPNQ)",
          pPune.x,
          pPune.y,
          "#065F46",
          "rgba(16, 185, 129, 0.45)",
          placedLabels,
          { bold: true, offsetX: 11, force: true, dotColor: "#10B981" }
        );
      }

      if (focusedCorridor) {
        const pDest = projectPoint(
          toCartesian(focusedCorridor.dest[0], focusedCorridor.dest[1]),
          rLon,
          rLat,
          radius,
          cx,
          cy
        );
        if (pDest.z > 0.1) {
          drawPillLabel(
            oCtx,
            `${focusedCorridor.destName} · ${focusedCorridor.tonnesLabel}`,
            pDest.x,
            pDest.y,
            "#065F46",
            "rgba(16, 185, 129, 0.5)",
            placedLabels,
            { bold: true, offsetX: -12, offsetY: -24, force: true, dotColor: "#10B981" }
          );
        }
      } else {
        const anchorCodes = mode === "mine" ? ["DE", "SE"] : ["NL", "SE"];
        for (const code of anchorCodes) {
          const hub = visibleHubs.find((h) => h.code === code);
          if (!hub) continue;
          const p = projectPoint(
            toCartesian(hub.coord[0], hub.coord[1]),
            rLon,
            rLat,
            radius,
            cx,
            cy
          );
          if (p.z > 0.25) {
            drawPillLabel(
              oCtx,
              hub.code === "NL" ? "Rotterdam (EU)" : hub.name,
              p.x,
              p.y,
              "#111827",
              "rgba(228, 228, 231, 0.9)",
              placedLabels,
              { offsetX: code === "SE" ? 10 : -106, offsetY: -15 }
            );
          }
        }
      }

      rafId = requestAnimationFrame(draw);
    };

    rafId = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(rafId);
      if (gl) {
        for (const t of glTextures) gl.deleteTexture(t);
        if (glProgram) gl.deleteProgram(glProgram);
      }
    };
  }, []);

  const onPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    targetRotLonRef.current = null;
    userDraggedRef.current = true;
    dragRef.current = { active: true, lastX: e.clientX, lastY: e.clientY };
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.lastX;
    const dy = e.clientY - dragRef.current.lastY;
    dragRef.current.lastX = e.clientX;
    dragRef.current.lastY = e.clientY;
    rotLonRef.current -= dx * 0.006;
    rotLatRef.current = Math.max(-0.9, Math.min(1.1, rotLatRef.current + dy * 0.005));
    velLonRef.current = -dx * 0.0012;
  };

  const onPointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    dragRef.current.active = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  };

  const focusCorridor = (lonLat: LonLat, id: string) => {
    setActiveId(id);
    targetRotLonRef.current = ((lonLat[0] + 10) / 2) * (Math.PI / 180);
  };

  const setMode = (m: "all" | "mine") => {
    setFilterMode(m);
    if (m === "mine") {
      userDraggedRef.current = false;
      targetRotLonRef.current = baseLon;
    }
  };

  return (
    <div className="space-y-6">
      {/* Hero Grid: Editorial headline + realistic textured WebGL Earth */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">
        <div className="lg:col-span-5 space-y-6">
          <div className="space-y-3">
            <div className="inline-flex items-center gap-2 rounded-full border border-[#E4E4E7] bg-white px-3 py-1 text-[12px] font-medium text-[#52525B]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#10B981]" />
              {overview.active_ets_period} · Active filings
            </div>
            <h1 className="text-[40px] sm:text-[46px] font-semibold tracking-[-0.04em] leading-[1.06] text-[#111827]">
              Global CBAM shipments into Europe
            </h1>
            <p className="text-[15px] leading-relaxed text-[#52525B] max-w-[400px]">
              Track your India-to-EU exports beside global trade corridors, fees, and savings in one ledger.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={() => onOpenSummary()}>
              Open Summary <ArrowRight className="h-4 w-4" />
            </Button>
            <div className="inline-flex rounded-lg bg-[#EFEFF2] p-0.5">
              {(["all", "mine"] as const).map((m) => (
                <button
                  key={m}
                  onClick={() => setMode(m)}
                  className={`rounded-md px-3 py-1.5 text-[12.5px] font-medium cursor-pointer transition-all ${
                    filterMode === m
                      ? "bg-white text-[#111827] shadow-[0_1px_2px_rgba(0,0,0,0.06)]"
                      : "text-[#52525B] hover:text-[#111827]"
                  }`}
                >
                  {m === "all" ? "All corridors" : "Your shipments"}
                </button>
              ))}
            </div>
          </div>

          {/* Crisp Portfolio Snapshot */}
          <div className="pt-4 border-t border-[#E6E6EA] grid grid-cols-3 gap-5">
            <div>
              <div className="text-[11.5px] font-medium text-[#71717A]">Net savings</div>
              <div className="mt-1 text-[20px] font-semibold tracking-[-0.025em] tabular-nums text-[#047857]">
                {formatEur(overview.total_savings_eur, true)}
              </div>
            </div>
            <div>
              <div className="text-[11.5px] font-medium text-[#71717A]">Liable volume</div>
              <div className="mt-1 text-[20px] font-semibold tracking-[-0.025em] tabular-nums text-[#111827]">
                {formatNum(overview.total_export_tonnes, 0)}{"\u00A0"}t
              </div>
              {exemptTonnes > 0 && (
                <div className="mt-0.5 text-[11px] text-[#71717A] tabular-nums">
                  Excludes {formatNum(exemptTonnes, 0)}{"\u00A0"}t exempt
                </div>
              )}
            </div>
            <div>
              <div className="text-[11.5px] font-medium text-[#71717A]">EU buyers</div>
              <div className="mt-1 text-[20px] font-semibold tracking-[-0.025em] tabular-nums text-[#111827]">
                {overview.buyers_count}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[12px] text-[#71717A]">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#10B981]" /> India → EU shipments
            </span>
            <span
              className={`inline-flex items-center gap-1.5 transition-opacity ${
                filterMode === "mine" ? "opacity-35" : "opacity-100"
              }`}
            >
              <span className="h-2 w-2 rounded-full bg-[#D99E3C]" /> Global flows
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-sm bg-[#4A947E]/70 ring-1 ring-[#10B981]/30" /> CBAM area
            </span>
          </div>
        </div>

        {/* Realistic 3D Earth with grounded contact shadow */}
        <div className="lg:col-span-7 flex flex-col items-center">
          <div className="relative w-full aspect-[1.12/1] max-w-[540px] 2xl:max-w-[590px]">
            {/* Wide soft studio contact shadow underneath sphere */}
            <div
              aria-hidden
              className="pointer-events-none absolute left-1/2 bottom-[1.5%] -translate-x-1/2 w-[62%] h-[9%] rounded-full"
              style={{
                background:
                  "radial-gradient(ellipse at center, rgba(15, 23, 42, 0.13) 0%, rgba(15, 23, 42, 0.04) 52%, rgba(15, 23, 42, 0) 78%)",
              }}
            />
            <canvas
              ref={glCanvasRef}
              className="absolute inset-0 w-full h-full pointer-events-none"
              aria-hidden
            />
            <canvas
              ref={overlayRef}
              onPointerDown={onPointerDown}
              onPointerMove={onPointerMove}
              onPointerUp={onPointerUp}
              onPointerLeave={onPointerUp}
              aria-label="Interactive realistic 3D globe showing CBAM trade corridors into Europe and UK"
              className="relative z-10 w-full h-full cursor-grab active:cursor-grabbing touch-none"
            />
          </div>
        </div>
      </div>

      {/* Live Shipment Route Cards */}
      {liveRoutes.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-[#111827]">
              Active shipments
            </h2>
            <span className="text-[12px] text-[#71717A]">From Pune, India</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
            {liveRoutes.map((lr) => {
              const selected = activeId === lr.id;
              return (
                <Card
                  key={lr.id}
                  onMouseEnter={() => focusCorridor(INDIA_PUNE_ORIGIN, lr.id)}
                  onMouseLeave={() => {
                    setActiveId(null);
                    targetRotLonRef.current = null;
                  }}
                  onClick={() => onOpenSummary(lr.runId)}
                  className={`p-4 cursor-pointer transition-all hover:border-[#A1A1AA] ${
                    selected ? "border-[#10B981] ring-1 ring-[#10B981]/20" : ""
                  }`}
                >
                  <div className="flex items-center justify-between text-[11.5px] font-medium text-[#71717A]">
                    <span>{countryName(lr.countryCode)}</span>
                    <span className="font-mono text-[#111827] tabular-nums">
                      {formatNum(lr.tonnes, 0)}{"\u00A0"}t
                    </span>
                  </div>
                  <div
                    className="mt-1.5 text-[13.5px] font-semibold text-[#111827] truncate"
                    title={lr.buyerName}
                  >
                    {lr.buyerName}
                  </div>
                  <div className="mt-0.5 text-[12px] text-[#71717A] truncate">
                    {lr.product}
                  </div>
                  <div className="mt-3 pt-2.5 border-t border-[#F4F4F5] flex items-center justify-between text-[12px]">
                    <span className="text-[#71717A]">CBAM impact</span>
                    <span
                      className={`tabular-nums font-medium shrink-0 ml-2 ${
                        lr.exempt ? "text-[#71717A]" : "text-[#047857]"
                      }`}
                    >
                      {lr.exempt ? "Exempt" : `${formatEur(lr.savingsEur, true)} saved`}
                    </span>
                  </div>
                </Card>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
