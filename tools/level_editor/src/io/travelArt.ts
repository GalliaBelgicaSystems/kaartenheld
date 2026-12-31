/** Travel journey scenery strip I/O via the vite dev API.
 *
 *  Each journey biome owns `assets/travels/<biome>.json` with a 3×8
 *  `grove` (origin side, cols 0–7) and a 3×8 `vista` (destination side,
 *  cols 8–15).  Rows 0–1 name tiles from the layout's own tileset
 *  (`<tileset>.<tile_id>`); row 2 names the 3 travel-sheet floor icons
 *  (`travel.forest_floor_icon_1/2/3`, all 3 distinct required).
 *
 *  `tools/screen_compiler/travel_art_compile.py` reads these exact
 *  files to emit `src/game/travel_art_content.c` (rebuilt automatically
 *  by `make` / Compile ROM).
 */

export const TRAVEL_STRIP_COLS = 8;
export const TRAVEL_STRIP_ROWS = 3;
export const TRAVEL_RAMP_BUDGET = 5;
export const TRAVEL_SHEET_URL = '/api/travel-sheet';

export const TRAVEL_SUPPORTED_TILESETS = [
  'forest',
  'village',
  'desolate_landscape',
  'swamp',
] as const;

export type TravelTilesetId = typeof TRAVEL_SUPPORTED_TILESETS[number];

export interface TravelBiomeLayout {
  biome: string;
  tileset: TravelTilesetId;
  grove: string[][];
  vista: string[][];
}

export interface TravelRouteSummary {
  id: string;
  name: string;
  destination_name: string;
  origin_biome: string;
  destination_biome: string;
}

export interface TravelFloorIcon {
  ref: string;
  label: string;
  sheetIndex: number;
  x: number;
  y: number;
}

export interface TravelArtPayload {
  layouts: TravelBiomeLayout[];
  routes: TravelRouteSummary[];
  supportedTilesets: string[];
  floorIcons: TravelFloorIcon[];
  sheetCols: number;
  sheetRows: number;
}

export async function fetchTravelArt(): Promise<TravelArtPayload> {
  const res = await fetch('/api/travel-art');
  if (!res.ok) throw new Error(`travel-art returned ${res.status}`);
  const body = await res.json();
  if (!body.success) throw new Error(body.error || 'travel-art load failed');
  return body as TravelArtPayload;
}

export async function saveTravelArt(layout: TravelBiomeLayout): Promise<void> {
  const res = await fetch('/api/save-travel-art', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ data: layout }),
  });
  const body = await res.json().catch(() => ({ success: false, error: `HTTP ${res.status}` }));
  if (!res.ok || !body.success) {
    throw new Error(body.error || `save-travel-art returned ${res.status}`);
  }
}
