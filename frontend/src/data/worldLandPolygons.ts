// Simplified offline world land polygons ([lon, lat] degrees) for dot-matrix orthographic globe
// Zero external CDN or GeoJSON fetches required.

export type LonLat = [number, number];

export const WORLD_LAND_POLYGONS: LonLat[][] = [
  // North America
  [
    [-168, 66], [-162, 70], [-140, 70], [-125, 71], [-110, 68], [-94, 69], [-83, 66],
    [-78, 62], [-64, 60], [-56, 52], [-66, 44], [-71, 41], [-76, 35], [-81, 25],
    [-83, 29], [-90, 29], [-97, 26], [-96, 19], [-88, 21], [-83, 10], [-78, 8],
    [-82, 8], [-88, 13], [-93, 15], [-105, 20], [-110, 24], [-115, 31], [-122, 37],
    [-125, 48], [-135, 58], [-152, 60], [-163, 55], [-166, 61],
  ],
  // Greenland
  [
    [-55, 60], [-42, 60], [-32, 68], [-18, 73], [-19, 81], [-38, 83], [-56, 81], [-69, 76], [-56, 68],
  ],
  // South America
  [
    [-78, 9], [-72, 11], [-61, 10], [-50, 1], [-35, -6], [-39, -15], [-42, -23],
    [-53, -34], [-62, -41], [-67, -54], [-73, -53], [-75, -42], [-72, -30], [-71, -18],
    [-81, -5], [-79, 2],
  ],
  // Eurasia (continental Europe + Asia + India)
  [
    [-9, 37], [-9, 43], [-2, 43], [-4, 48], [2, 51], [8, 54], [10, 58], [5, 61],
    [11, 65], [18, 69], [28, 71], [39, 68], [43, 66], [58, 69], [72, 72], [95, 74],
    [115, 74], [140, 72], [170, 68], [176, 64], [160, 58], [156, 51], [141, 52],
    [135, 44], [129, 39], [126, 35], [121, 39], [122, 31], [120, 23], [110, 20],
    [108, 13], [104, 10], [101, 14], [103, 1], [99, 8], [97, 16], [90, 22],
    [85, 20], [80, 13], [77, 8], [73, 16], [70, 22], [66, 25], [58, 25], [50, 29],
    [56, 24], [52, 16], [44, 13], [39, 21], [35, 29], [36, 36], [28, 36], [26, 40],
    [22, 37], [19, 41], [14, 46], [16, 40], [11, 44], [5, 43], [0, 39], [-5, 36],
  ],
  // India + Sri Lanka small island polish
  [[79.8, 9.8], [81.8, 7.2], [80.4, 5.9], [79.6, 7.6]],
  // UK & Ireland
  [[-6, 50], [2, 51], [1, 55], [-2, 58], [-5, 58], [-6, 54]],
  // Iceland
  [[-24, 64], [-14, 64], [-14, 66], [-23, 66]],
  // Japan
  [[130, 31], [135, 34], [141, 36], [145, 43], [141, 44], [139, 38], [133, 35]],
  // Africa
  [
    [-17, 15], [-16, 21], [-10, 31], [-5, 36], [3, 37], [11, 37], [11, 33], [20, 32],
    [26, 31], [33, 31], [39, 21], [43, 12], [51, 12], [49, 5], [41, -2], [40, -14],
    [35, -20], [33, -27], [28, -33], [18, -34], [15, -26], [12, -16], [12, -6],
    [9, 4], [1, 6], [-8, 5], [-14, 9],
  ],
  // Madagascar
  [[44, -25], [47, -25], [50, -13], [47, -15]],
  // Sumatra & Java / Borneo
  [[95, 5], [105, -6], [115, -8], [110, -5], [99, 2]],
  [[109, 1], [117, 6], [118, 1], [114, -3], [110, -2]],
  // Australia
  [
    [114, -22], [122, -18], [131, -12], [136, -12], [142, -11], [148, -19], [153, -27],
    [150, -37], [141, -38], [133, -32], [124, -34], [115, -34], [113, -27],
  ],
  // New Zealand
  [[167, -46], [174, -41], [177, -37], [174, -36], [171, -43]],
];

export interface GlobalCorridor {
  id: string;
  originName: string;
  originCountry: string;
  origin: LonLat;
  destName: string;
  destCountry: string;
  dest: LonLat;
  sector: string;
  tonnesLabel: string;
  isLivePortfolio: boolean;
  speed: number;
  phase: number;
}

export const EU_HUBS: Array<{ name: string; code: string; coord: LonLat }> = [
  { name: "Rotterdam", code: "NL", coord: [4.48, 51.92] },
  { name: "Hamburg", code: "DE", coord: [9.99, 53.55] },
  { name: "Gothenburg", code: "SE", coord: [11.97, 57.71] },
  { name: "Vienna", code: "AT", coord: [16.37, 48.21] },
  { name: "Oslo", code: "NO", coord: [10.75, 59.91] },
  { name: "London", code: "UK", coord: [-0.12, 51.51] },
];

export const GLOBAL_CBAM_CORRIDORS: GlobalCorridor[] = [
  // Global reference CBAM trade flows into Europe
  { id: "cn-nl", originName: "Shanghai", originCountry: "China", origin: [121.47, 31.23], destName: "Rotterdam", destCountry: "NL", dest: [4.48, 51.92], sector: "Steel & Aluminium", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.19, phase: 0.1 },
  { id: "tr-de", originName: "İskenderun", originCountry: "Turkey", origin: [36.17, 36.59], destName: "Hamburg", destCountry: "DE", dest: [9.99, 53.55], sector: "Iron & Steel", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.23, phase: 0.35 },
  { id: "kr-nl", originName: "Busan", originCountry: "South Korea", origin: [129.04, 35.18], destName: "Rotterdam", destCountry: "NL", dest: [4.48, 51.92], sector: "Steel Coils", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.17, phase: 0.62 },
  { id: "br-de", originName: "Santos", originCountry: "Brazil", origin: [-46.33, -23.96], destName: "Hamburg", destCountry: "DE", dest: [9.99, 53.55], sector: "Pig Iron & Steel", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.16, phase: 0.22 },
  { id: "eg-at", originName: "Alexandria", originCountry: "Egypt", origin: [29.92, 31.2], destName: "Vienna", destCountry: "AT", dest: [16.37, 48.21], sector: "Fertiliser & Cement", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.24, phase: 0.48 },
  { id: "us-uk", originName: "New Orleans", originCountry: "United States", origin: [-90.07, 29.95], destName: "London", destCountry: "UK", dest: [-0.12, 51.51], sector: "Aluminium", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.18, phase: 0.78 },
  { id: "ae-no", originName: "Jebel Ali", originCountry: "UAE", origin: [55.06, 25.0], destName: "Oslo", destCountry: "NO", dest: [10.75, 59.91], sector: "Aluminium", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.21, phase: 0.15 },
  { id: "vn-se", originName: "Haiphong", originCountry: "Vietnam", origin: [106.68, 20.84], destName: "Gothenburg", destCountry: "SE", dest: [11.97, 57.71], sector: "Steel", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.15, phase: 0.88 },
  { id: "au-nl", originName: "Gladstone", originCountry: "Australia", origin: [151.26, -23.84], destName: "Rotterdam", destCountry: "NL", dest: [4.48, 51.92], sector: "Aluminium", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.14, phase: 0.42 },
  { id: "za-de", originName: "Durban", originCountry: "South Africa", origin: [31.02, -29.86], destName: "Hamburg", destCountry: "DE", dest: [9.99, 53.55], sector: "Steel & Ferroalloys", tonnesLabel: "Benchmark flow", isLivePortfolio: false, speed: 0.17, phase: 0.56 },
];

export const INDIA_PUNE_ORIGIN: LonLat = [73.86, 18.76];

export const EU_DEST_COORDS: Record<string, { name: string; coord: LonLat }> = {
  DE: { name: "Hamburg", coord: [9.99, 53.55] },
  NL: { name: "Rotterdam", coord: [4.48, 51.92] },
  SE: { name: "Gothenburg", coord: [11.97, 57.71] },
  AT: { name: "Vienna", coord: [16.37, 48.21] },
  NO: { name: "Oslo", coord: [10.75, 59.91] },
  IS: { name: "Reykjavik", coord: [-21.94, 64.15] },
  UK: { name: "London", coord: [-0.12, 51.51] },
};

export function pointInPolygon(lon: number, lat: number, poly: LonLat[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i][0];
    const yi = poly[i][1];
    const xj = poly[j][0];
    const yj = poly[j][1];
    const intersect = yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi + 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

export function generateFibonacciLandDots(sampleCount = 6800): Array<[number, number, number]> {
  const dots: Array<[number, number, number]> = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < sampleCount; i++) {
    const y = 1 - (i / (sampleCount - 1)) * 2; // +1 (N pole) to -1 (S pole)
    const latDeg = (Math.asin(Math.max(-1, Math.min(1, y))) * 180) / Math.PI;
    if (latDeg < -55 || latDeg > 82) continue;
    const radius = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    const x = Math.sin(theta) * radius;
    const z = Math.cos(theta) * radius;
    const lonDeg = (Math.atan2(x, z) * 180) / Math.PI;

    for (const poly of WORLD_LAND_POLYGONS) {
      if (pointInPolygon(lonDeg, latDeg, poly)) {
        dots.push([x, y, z]);
        break;
      }
    }
  }
  return dots;
}

export function generateLandDots(stepDeg = 3.6): Array<[number, number]> {
  const dots: Array<[number, number]> = [];
  for (let lat = -54; lat <= 78; lat += stepDeg) {
    // Slightly reduce longitude density near poles for even visual dot distribution
    const lonStep = stepDeg / Math.max(0.32, Math.cos((lat * Math.PI) / 180));
    for (let lon = -178; lon <= 178; lon += lonStep) {
      for (const poly of WORLD_LAND_POLYGONS) {
        if (pointInPolygon(lon, lat, poly)) {
          dots.push([lon, lat]);
          break;
        }
      }
    }
  }
  return dots;
}
