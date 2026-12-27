import React, { useEffect, useMemo, useState } from 'react';
import {
  TRAVEL_RAMP_BUDGET,
  TRAVEL_SHEET_URL,
  TRAVEL_STRIP_COLS,
  TRAVEL_STRIP_ROWS,
  TravelBiomeLayout,
  TravelFloorIcon,
  TravelRouteSummary,
  TravelTilesetId,
  fetchTravelArt,
  saveTravelArt,
} from './io/travelArt';
import { TileDefinition, getTileset } from './model/Tileset';

/** Travel Art Studio: visual editor for `assets/travels/<biome>.json`.
 *
 *  Each biome defines two 3×8 strips:
 *   - `grove` (origin side, cols 0–7)
 *   - `vista` (destination side, cols 8–15)
 *  Rows 0–1 hold tiles from the biome's own tileset (`<tileset>.<tile_id>`).
 *  Row 2 holds the 3 travel-sheet floor icons (`travel.forest_floor_icon_1/2/3`,
 *  all 3 distinct required).
 *
 *  The live route preview below composes origin.grove + dest.vista across
 *  every journey route and checks the 3-ramp CRAM budget in real time.
 */

const EDIT_CELL_PX = 36;
const PREVIEW_CELL_PX = 24;
const PALETTE_CELL_PX = 32;

function cloneLayout(l: TravelBiomeLayout): TravelBiomeLayout {
  return {
    biome: l.biome,
    tileset: l.tileset,
    grove: l.grove.map((r) => r.slice()),
    vista: l.vista.map((r) => r.slice()),
  };
}

function floorIconByRef(icons: TravelFloorIcon[], ref: string): TravelFloorIcon | undefined {
  return icons.find((f) => f.ref === ref);
}

function tileDefFromRef(ref: string): { tileset: string; tileId: string; def?: TileDefinition } {
  const dot = ref.indexOf('.');
  if (dot < 0) return { tileset: '', tileId: ref };
  const tileset = ref.slice(0, dot);
  const tileId = ref.slice(dot + 1);
  if (tileset === 'travel') return { tileset, tileId };
  const ts = getTileset(tileset);
  const def = ts.tiles.find((t) => t.id === tileId);
  return { tileset, tileId, def };
}

function defaultTileRef(tileset: string): string {
  const ts = getTileset(tileset);
  const preferred =
    ts.tiles.find((t) => t.id.includes('plain_floor_1')) ||
    ts.tiles.find((t) => t.walkable) ||
    ts.tiles[0];
  return preferred ? `${tileset}.${preferred.id}` : `${tileset}.unknown`;
}

function validateHalf(half: string[][], tileset: string, icons: TravelFloorIcon[], name: string): string | null {
  if (half.length !== TRAVEL_STRIP_ROWS || half.some((r) => r.length !== TRAVEL_STRIP_COLS)) {
    return `${name} must be ${TRAVEL_STRIP_ROWS}×${TRAVEL_STRIP_COLS}`;
  }
  const allowedFloors = new Set(icons.map((i) => i.ref));
  for (let r = 0; r < 2; r++) {
    for (let c = 0; c < TRAVEL_STRIP_COLS; c++) {
      if (!half[r][c].startsWith(`${tileset}.`)) {
        return `${name} (${c},${r}): "${half[r][c]}" must belong to "${tileset}"`;
      }
    }
  }
  const usedFloors = new Set<string>();
  for (let c = 0; c < TRAVEL_STRIP_COLS; c++) {
    const ref = half[2][c];
    if (!allowedFloors.has(ref)) {
      return `${name} (${c},2): "${ref}" must be a travel floor icon`;
    }
    usedFloors.add(ref);
  }
  if (usedFloors.size !== 3) {
    return `${name} ground row must use all 3 distinct floor icons (currently ${usedFloors.size}/3)`;
  }
  return null;
}

function routeRampUsage(
  originLayout: TravelBiomeLayout,
  destLayout: TravelBiomeLayout,
): string[] {
  const seen: string[] = [];
  const collect = (lay: TravelBiomeLayout, half: string[][]) => {
    for (let r = 0; r < 2; r++) {
      for (let c = 0; c < TRAVEL_STRIP_COLS; c++) {
        const { def } = tileDefFromRef(half[r][c]);
        const ramp = def?.palette ? `${lay.tileset}:${def.palette}` : `${lay.tileset}:(untagged)`;
        if (!seen.includes(ramp)) seen.push(ramp);
      }
    }
  };
  collect(originLayout, originLayout.grove);
  collect(destLayout, destLayout.vista);
  return seen;
}

const FloorSprite: React.FC<{
  icon: TravelFloorIcon;
  size: number;
  sheetCols: number;
  sheetRows: number;
}> = ({ icon, size, sheetCols, sheetRows }) => (
  <span
    style={{
      display: 'block',
      width: size,
      height: size,
      backgroundImage: `url(${TRAVEL_SHEET_URL})`,
      backgroundSize: `${sheetCols * size}px ${sheetRows * size}px`,
      backgroundPosition: `${-icon.x * size}px ${-icon.y * size}px`,
      imageRendering: 'pixelated',
    }}
  />
);

export const TravelArtStudio: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const [savedLayouts, setSavedLayouts] = useState<TravelBiomeLayout[]>([]);
  const [routes, setRoutes] = useState<TravelRouteSummary[]>([]);
  const [supportedTilesets, setSupportedTilesets] = useState<string[]>([]);
  const [floorIcons, setFloorIcons] = useState<TravelFloorIcon[]>([]);
  const [sheetCols, setSheetCols] = useState(20);
  const [sheetRows, setSheetRows] = useState(5);

  const [activeBiome, setActiveBiome] = useState<string>('');
  const [draft, setDraft] = useState<TravelBiomeLayout | null>(null);
  const [dirty, setDirty] = useState(false);
  const [status, setStatus] = useState<{ msg: string; kind: 'info' | 'ok' | 'err' } | null>(null);
  const [loading, setLoading] = useState(true);

  const [brush, setBrush] = useState<string>('');
  const [tileFilter, setTileFilter] = useState('');
  const [painting, setPainting] = useState(false);
  const [showAllRoutes, setShowAllRoutes] = useState(false);

  useEffect(() => {
    fetchTravelArt()
      .then((payload) => {
        setSavedLayouts(payload.layouts);
        setRoutes(payload.routes);
        setSupportedTilesets(payload.supportedTilesets);
        setFloorIcons(payload.floorIcons);
        setSheetCols(payload.sheetCols);
        setSheetRows(payload.sheetRows);
        if (payload.layouts.length > 0) {
          const first = payload.layouts[0];
          setActiveBiome(first.biome);
          setDraft(cloneLayout(first));
          setBrush(first.grove[0]?.[0] || defaultTileRef(first.tileset));
        }
        setLoading(false);
      })
      .catch((e) => {
        setStatus({ msg: `Load failed: ${e.message}`, kind: 'err' });
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    const stop = () => setPainting(false);
    window.addEventListener('pointerup', stop);
    return () => window.removeEventListener('pointerup', stop);
  }, []);

  const selectBiome = (biome: string) => {
    if (biome === activeBiome) return;
    if (dirty && !window.confirm(`Discard unsaved changes to "${activeBiome}"?`)) return;
    const found = savedLayouts.find((l) => l.biome === biome);
    if (!found) return;
    setActiveBiome(biome);
    setDraft(cloneLayout(found));
    setDirty(false);
    setStatus(null);
    setTileFilter('');
    if (!brush.startsWith('travel.')) {
      setBrush(found.grove[0]?.[0] || defaultTileRef(found.tileset));
    }
  };

  const activeTileset = useMemo(
    () => (draft ? getTileset(draft.tileset) : null),
    [draft?.tileset],
  );

  const filteredTiles = useMemo(() => {
    if (!activeTileset) return [];
    const q = tileFilter.trim().toLowerCase();
    if (!q) return activeTileset.tiles;
    return activeTileset.tiles.filter(
      (t) =>
        t.id.toLowerCase().includes(q) ||
        t.label.toLowerCase().includes(q) ||
        (t.palette || '').toLowerCase().includes(q),
    );
  }, [activeTileset, tileFilter]);

  const validationError = useMemo(() => {
    if (!draft || floorIcons.length === 0) return null;
    return (
      validateHalf(draft.grove, draft.tileset, floorIcons, 'grove') ||
      validateHalf(draft.vista, draft.tileset, floorIcons, 'vista')
    );
  }, [draft, floorIcons]);

  const layoutMap = useMemo(() => {
    const m = new Map<string, TravelBiomeLayout>();
    for (const l of savedLayouts) m.set(l.biome, l);
    if (draft) m.set(draft.biome, draft);
    return m;
  }, [savedLayouts, draft]);

  const visibleRoutes = useMemo(() => {
    if (!draft) return [];
    if (showAllRoutes) return routes;
    return routes.filter(
      (r) => r.origin_biome === draft.biome || r.destination_biome === draft.biome,
    );
  }, [routes, draft, showAllRoutes]);

  const paintCell = (half: 'grove' | 'vista', r: number, c: number) => {
    if (!draft || !brush) return;
    const isFloorRow = r === 2;
    const brushIsFloor = brush.startsWith('travel.');
    if (isFloorRow && !brushIsFloor) {
      setStatus({ msg: 'Row 2 (ground) uses the 3 travel floor icons below.', kind: 'info' });
      return;
    }
    if (!isFloorRow && brushIsFloor) {
      setStatus({ msg: 'Rows 0–1 (scenery) use world tiles from the biome tileset.', kind: 'info' });
      return;
    }
    if (draft[half][r][c] === brush) return;
    setDraft((prev) => {
      if (!prev) return prev;
      const next = cloneLayout(prev);
      next[half][r][c] = brush;
      return next;
    });
    setDirty(true);
    setStatus(null);
  };

  const cycleFloorRow = (half: 'grove' | 'vista') => {
    if (!draft || floorIcons.length !== 3) return;
    setDraft((prev) => {
      if (!prev) return prev;
      const next = cloneLayout(prev);
      next[half][2] = Array.from({ length: TRAVEL_STRIP_COLS }, (_, c) => floorIcons[c % 3].ref);
      return next;
    });
    setDirty(true);
    setStatus(null);
  };

  const handleTilesetChange = (newTs: TravelTilesetId) => {
    if (!draft || newTs === draft.tileset) return;
    if (!window.confirm(`Switch "${draft.biome}" tileset to "${newTs}"? Rows 0–1 will be reset to a default "${newTs}" tile.`)) {
      return;
    }
    const fill = defaultTileRef(newTs);
    setDraft((prev) => {
      if (!prev) return prev;
      const next = cloneLayout(prev);
      next.tileset = newTs;
      for (let r = 0; r < 2; r++) {
        next.grove[r] = Array(TRAVEL_STRIP_COLS).fill(fill);
        next.vista[r] = Array(TRAVEL_STRIP_COLS).fill(fill);
      }
      return next;
    });
    setBrush(fill);
    setDirty(true);
    setTileFilter('');
    setStatus(null);
  };

  const handleRevert = () => {
    const orig = savedLayouts.find((l) => l.biome === activeBiome);
    if (!orig) return;
    setDraft(cloneLayout(orig));
    setDirty(false);
    setStatus(null);
  };

  const handleSave = async () => {
    if (!draft) return;
    if (validationError) {
      setStatus({ msg: validationError, kind: 'err' });
      return;
    }
    try {
      await saveTravelArt(draft);
      setSavedLayouts((prev) =>
        prev.map((l) => (l.biome === draft.biome ? cloneLayout(draft) : l)),
      );
      setDirty(false);
      setStatus({
        msg: `Saved assets/travels/${draft.biome}.json — click Compile ROM (or run make travel-art) to rebuild.`,
        kind: 'ok',
      });
    } catch (e: any) {
      setStatus({ msg: `Save failed: ${e.message}`, kind: 'err' });
    }
  };

  const renderCell = (ref: string, size: number) => {
    if (ref.startsWith('travel.')) {
      const icon = floorIconByRef(floorIcons, ref);
      if (icon) {
        return <FloorSprite icon={icon} size={size} sheetCols={sheetCols} sheetRows={sheetRows} />;
      }
      return <span style={{ display: 'block', width: size, height: size, background: '#c9a', fontSize: 10 }}>?</span>;
    }
    const { def } = tileDefFromRef(ref);
    if (!def) {
      return (
        <span
          style={{
            display: 'flex',
            width: size,
            height: size,
            background: '#fcc',
            color: '#900',
            fontSize: 10,
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          ?
        </span>
      );
    }
    return (
      <img
        src={def.image_url}
        alt={def.label}
        width={size}
        height={size}
        style={{ display: 'block', imageRendering: 'pixelated' }}
        draggable={false}
      />
    );
  };

  const renderEditableHalf = (half: 'grove' | 'vista', title: string, subtitle: string) => {
    if (!draft) return null;
    const rows = draft[half];
    return (
      <div style={{ background: '#e8e0cf', border: '1px solid #b8ab92', borderRadius: 6, padding: 10 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 6 }}>
          <div>
            <strong>{title}</strong>{' '}
            <span style={{ fontSize: 11, color: '#555' }}>{subtitle}</span>
          </div>
          <button
            style={{ fontSize: 11, padding: '2px 6px' }}
            onClick={() => cycleFloorRow(half)}
            title="Fill ground row with 1-2-3-1-2-3-1-2 pattern"
          >
            Cycle floor
          </button>
        </div>
        <div
          style={{
            display: 'inline-grid',
            gridTemplateColumns: `auto repeat(${TRAVEL_STRIP_COLS}, ${EDIT_CELL_PX}px)`,
            gap: 1,
            background: '#8d7f66',
            padding: 1,
            userSelect: 'none',
          }}
        >
          {rows.map((row, r) => (
            <React.Fragment key={r}>
              <div
                style={{
                  width: 38,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 10,
                  fontWeight: 600,
                  color: r === 2 ? '#5a3b14' : '#333',
                  background: r === 2 ? '#dfd0b3' : '#f4efe4',
                }}
              >
                {r === 2 ? 'Ground' : `Row ${r}`}
              </div>
              {row.map((ref, c) => {
                const { def } = tileDefFromRef(ref);
                const tip = ref.startsWith('travel.')
                  ? `${ref} (${half} col ${c}, ground)`
                  : `${ref}${def?.palette ? ` [ramp: ${def.palette}]` : ''} (${half} col ${c}, row ${r})`;
                return (
                  <div
                    key={`${r}-${c}`}
                    title={tip}
                    onPointerDown={(e) => {
                      if (e.button === 2) return;
                      setPainting(true);
                      paintCell(half, r, c);
                    }}
                    onPointerEnter={() => {
                      if (painting) paintCell(half, r, c);
                    }}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setBrush(ref);
                      setStatus({ msg: `Picked ${ref}`, kind: 'info' });
                    }}
                    style={{
                      width: EDIT_CELL_PX,
                      height: EDIT_CELL_PX,
                      cursor: 'crosshair',
                      outline: r === 2 ? '1px solid rgba(120,75,20,0.45)' : 'none',
                      background: '#222',
                    }}
                  >
                    {renderCell(ref, EDIT_CELL_PX)}
                  </div>
                );
              })}
            </React.Fragment>
          ))}
        </div>
      </div>
    );
  };

  const brushInfo = brush ? tileDefFromRef(brush) : null;

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(0,0,0,0.58)',
        zIndex: 60,
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
      }}
      onClick={() => {
        if (dirty && !window.confirm(`Discard unsaved changes to "${activeBiome}"?`)) return;
        onClose();
      }}
    >
      <div
        style={{
          background: '#f4efe4',
          color: '#222',
          width: 'min(1180px, 97vw)',
          maxHeight: '94vh',
          overflow: 'auto',
          padding: 16,
          borderRadius: 8,
          boxShadow: '0 12px 40px rgba(0,0,0,0.45)',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <div>
            <h2 style={{ margin: 0 }}>Travel Art Studio</h2>
            <div style={{ fontSize: 12, color: '#555' }}>
              Edit the 16×3 biome scenery strip shown at the top of the traveling screen (<code>assets/travels/*.json</code>).
              Click or drag to paint; right-click a cell to pick.
            </div>
          </div>
          <button
            onClick={() => {
              if (dirty && !window.confirm(`Discard unsaved changes to "${activeBiome}"?`)) return;
              onClose();
            }}
          >
            Close
          </button>
        </div>

        {loading && <div>Loading travel strips...</div>}

        {!loading && draft && (
          <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
            {/* Sidebar: biome list */}
            <div style={{ minWidth: 160 }}>
              <div style={{ fontWeight: 'bold', marginBottom: 6 }}>Biomes</div>
              {savedLayouts.map((l) => {
                const isSelected = l.biome === activeBiome;
                const usedIn = routes.filter(
                  (r) => r.origin_biome === l.biome || r.destination_biome === l.biome,
                ).length;
                return (
                  <button
                    key={l.biome}
                    onClick={() => selectBiome(l.biome)}
                    style={{
                      display: 'block',
                      width: '100%',
                      textAlign: 'left',
                      marginBottom: 4,
                      padding: '6px 8px',
                      fontWeight: isSelected ? 'bold' : 'normal',
                      background: isSelected ? '#2471a3' : '#e6decb',
                      color: isSelected ? '#fff' : '#222',
                      border: '1px solid #998e78',
                      borderRadius: 4,
                      cursor: 'pointer',
                    }}
                  >
                    <div>
                      {l.biome}
                      {isSelected && dirty ? ' *' : ''}
                    </div>
                    <div style={{ fontSize: 10, opacity: 0.85 }}>
                      {l.tileset} · {usedIn} route{usedIn === 1 ? '' : 's'}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Main editor area */}
            <div style={{ flex: 1, minWidth: 0 }}>
              {/* Action bar */}
              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  gap: 10,
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  marginBottom: 10,
                  padding: '6px 10px',
                  background: '#e8e0cf',
                  borderRadius: 6,
                  border: '1px solid #c5b9a3',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span style={{ fontWeight: 'bold', fontSize: 15 }}>{draft.biome}</span>
                  <label style={{ fontSize: 12 }}>
                    Tileset:{' '}
                    <select
                      value={draft.tileset}
                      onChange={(e) => handleTilesetChange(e.target.value as TravelTilesetId)}
                    >
                      {supportedTilesets.map((ts) => (
                        <option key={ts} value={ts}>
                          {ts}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  {dirty && (
                    <button onClick={handleRevert} title="Revert unsaved edits">
                      Revert
                    </button>
                  )}
                  <button
                    onClick={handleSave}
                    disabled={!dirty || !!validationError}
                    style={{
                      background: !dirty || validationError ? '#bbb' : '#27ae60',
                      color: '#fff',
                      fontWeight: 'bold',
                      padding: '5px 12px',
                      border: 'none',
                      borderRadius: 4,
                      cursor: !dirty || validationError ? 'not-allowed' : 'pointer',
                    }}
                  >
                    💾 Save {draft.biome}.json
                  </button>
                </div>
              </div>

              {validationError && (
                <div style={{ marginBottom: 8, padding: '6px 10px', background: '#fdecea', color: '#922', borderRadius: 4, fontSize: 12 }}>
                  {validationError}
                </div>
              )}

              {status && (
                <div
                  style={{
                    marginBottom: 8,
                    padding: '6px 10px',
                    borderRadius: 4,
                    fontSize: 12,
                    background: status.kind === 'ok' ? '#e8f6ec' : status.kind === 'err' ? '#fdecea' : '#eaf2f8',
                    color: status.kind === 'ok' ? '#1f6a34' : status.kind === 'err' ? '#922' : '#1b4f72',
                  }}
                >
                  {status.msg}
                </div>
              )}

              {/* Side-by-side 3×8 grids */}
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, marginBottom: 12 }}>
                {renderEditableHalf('grove', 'Grove (origin)', 'cols 0–7')}
                {renderEditableHalf('vista', 'Vista (destination)', 'cols 8–15')}
              </div>

              {/* Active brush & palettes */}
              <div style={{ background: '#e8e0cf', border: '1px solid #b8ab92', borderRadius: 6, padding: 10, marginBottom: 12 }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ fontWeight: 'bold', fontSize: 13 }}>Brush:</span>
                    <div style={{ width: 28, height: 28, border: '2px solid #c00', background: '#222' }}>
                      {brush && renderCell(brush, 28)}
                    </div>
                    <span style={{ fontSize: 12 }}>
                      <code>{brush}</code>
                      {brushInfo?.def?.palette ? ` · ramp: ${brushInfo.def.palette}` : ''}
                      {brush.startsWith('travel.') ? ' · ground row only' : ' · rows 0–1 only'}
                    </span>
                  </div>
                  <input
                    type="text"
                    value={tileFilter}
                    onChange={(e) => setTileFilter(e.target.value)}
                    placeholder="Filter tiles or ramp..."
                    style={{ width: 190, padding: '3px 6px', fontSize: 12 }}
                  />
                </div>

                {/* Ground floor brushes */}
                <div style={{ marginBottom: 8 }}>
                  <div style={{ fontSize: 11, fontWeight: 600, color: '#5a3b14', marginBottom: 4 }}>
                    Ground row (row 2 — must include all 3 distinct icons):
                  </div>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {floorIcons.map((icon) => {
                      const active = brush === icon.ref;
                      return (
                        <button
                          key={icon.ref}
                          onClick={() => setBrush(icon.ref)}
                          title={icon.ref}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            gap: 6,
                            padding: '3px 8px',
                            background: active ? '#d7e9f7' : '#f4efe4',
                            border: active ? '2px solid #c00' : '1px solid #998e78',
                            borderRadius: 4,
                            cursor: 'pointer',
                            fontSize: 11,
                          }}
                        >
                          <FloorSprite icon={icon} size={24} sheetCols={sheetCols} sheetRows={sheetRows} />
                          <span>{icon.label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* World tileset brushes */}
                <div>
                  <div style={{ fontSize: 11, fontWeight: 600, color: '#333', marginBottom: 4 }}>
                    {draft.tileset} tiles (rows 0–1, {filteredTiles.length}/{activeTileset?.tiles.length || 0}):
                  </div>
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: `repeat(auto-fill, ${PALETTE_CELL_PX + 4}px)`,
                      gap: 3,
                      maxHeight: 170,
                      overflowY: 'auto',
                      padding: 4,
                      background: '#d9d0bd',
                      borderRadius: 4,
                    }}
                  >
                    {filteredTiles.map((t) => {
                      const ref = `${draft.tileset}.${t.id}`;
                      const active = brush === ref;
                      return (
                        <div
                          key={t.id}
                          onClick={() => setBrush(ref)}
                          title={`${t.label}\n${ref}${t.palette ? `\nramp: ${t.palette}` : ''}`}
                          style={{
                            width: PALETTE_CELL_PX + 4,
                            height: PALETTE_CELL_PX + 4,
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            background: '#222',
                            border: active ? '2px solid #c00' : '1px solid #777',
                            boxSizing: 'border-box',
                            cursor: 'pointer',
                          }}
                        >
                          <img
                            src={t.image_url}
                            alt={t.label}
                            width={PALETTE_CELL_PX}
                            height={PALETTE_CELL_PX}
                            style={{ display: 'block', imageRendering: 'pixelated' }}
                            draggable={false}
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Composed route previews + CRAM ramp budget */}
              <div style={{ background: '#e8e0cf', border: '1px solid #b8ab92', borderRadius: 6, padding: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <strong>Live Route Previews (16×3 composed strips)</strong>
                  <label style={{ fontSize: 12, cursor: 'pointer' }}>
                    <input
                      type="checkbox"
                      checked={showAllRoutes}
                      onChange={(e) => setShowAllRoutes(e.target.checked)}
                    />{' '}
                    Show all routes ({routes.length})
                  </label>
                </div>

                {visibleRoutes.length === 0 ? (
                  <div style={{ fontSize: 12, color: '#666' }}>
                    No routes currently reference <code>{draft.biome}</code>.
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {visibleRoutes.map((route) => {
                      const oLay = layoutMap.get(route.origin_biome);
                      const dLay = layoutMap.get(route.destination_biome);
                      if (!oLay || !dLay) return null;
                      const ramps = routeRampUsage(oLay, dLay);
                      const overBudget = ramps.length > TRAVEL_RAMP_BUDGET;
                      return (
                        <div
                          key={route.id}
                          style={{
                            background: '#f4efe4',
                            border: '1px solid #c5b9a3',
                            borderRadius: 4,
                            padding: 8,
                          }}
                        >
                          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                            <div style={{ fontSize: 12 }}>
                              <strong>{route.name}</strong>{' '}
                              <span style={{ color: '#555' }}>
                                (<code>{route.id}</code>: {route.origin_biome} → {route.destination_biome})
                              </span>
                            </div>
                            <span
                              style={{
                                fontSize: 11,
                                fontWeight: 600,
                                padding: '2px 7px',
                                borderRadius: 10,
                                background: overBudget ? '#fdf0d5' : '#e0f2e6',
                                color: overBudget ? '#8a5200' : '#1f6a34',
                                border: `1px solid ${overBudget ? '#e0b35a' : '#8bc79e'}`,
                              }}
                              title={ramps.join(', ')}
                            >
                              {ramps.length}/{TRAVEL_RAMP_BUDGET} ramps — {overBudget ? 'approx (slots cycle)' : 'exact'}
                            </span>
                          </div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                            <div
                              style={{
                                display: 'inline-grid',
                                gridTemplateColumns: `repeat(${TRAVEL_STRIP_COLS * 2}, ${PREVIEW_CELL_PX}px)`,
                                gap: 0,
                                border: '1px solid #555',
                                background: '#111',
                              }}
                            >
                              {[0, 1, 2].map((r) => (
                                <React.Fragment key={r}>
                                  {oLay.grove[r].map((ref, c) => (
                                    <div key={`o-${r}-${c}`} style={{ width: PREVIEW_CELL_PX, height: PREVIEW_CELL_PX }}>
                                      {renderCell(ref, PREVIEW_CELL_PX)}
                                    </div>
                                  ))}
                                  {dLay.vista[r].map((ref, c) => (
                                    <div key={`d-${r}-${c}`} style={{ width: PREVIEW_CELL_PX, height: PREVIEW_CELL_PX }}>
                                      {renderCell(ref, PREVIEW_CELL_PX)}
                                    </div>
                                  ))}
                                </React.Fragment>
                              ))}
                            </div>
                            <div style={{ fontSize: 11, color: '#555' }}>
                              Ramps: {ramps.map((rm) => <code key={rm} style={{ marginRight: 5 }}>{rm}</code>)}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
