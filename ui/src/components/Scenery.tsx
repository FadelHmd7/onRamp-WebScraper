// The robot city behind the yard and the login page: a sky, a skyline with a
// tower, and blossom trees. Pure decoration (aria-hidden), drawn in SVG so it
// stays crisp at any size; every colour is a CSS variable, so the same drawing
// is a soft spring morning in the light theme and a neon night in the dark one.

/** Window positions, as [x, y] on the skyline's 1200 x 220 canvas. */
const WINDOWS: [number, number][] = [
  [52, 150], [52, 172], [70, 150], [124, 120], [124, 146], [142, 172], [214, 160], [232, 160],
  [296, 96], [296, 124], [314, 152], [296, 180], [398, 140], [416, 166], [488, 178], [742, 170],
  [760, 144], [818, 110], [836, 138], [818, 166], [912, 158], [930, 132], [1002, 172], [1020, 146],
  [1088, 122], [1106, 150], [1088, 178], [1160, 168],
]; // prettier-ignore

export function Skyline() {
  return (
    <svg
      className="skyline"
      viewBox="0 0 1200 220"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      {/* far row */}
      <path
        className="skyline-far"
        d="M0 220V150h40v-30h50v50h30V96h44v64h36v-40h50v60h40V70h30v-18h14v18h30v110h46v-56h50v56h60V112h40v68h70V84h24l14-40 14 40h24v96h60v-52h44v52h40v-90h56v90h36v-64h50v64h44V104h40v76h50v-48h46v48h36v40z"
      />
      {/* near row, with the tower */}
      <path
        className="skyline-near"
        d="M0 220v-44h36v-40h54v40h22v-70h46v70h40v-34h50v34h30V90h50v86h40v-56h44v56h60v-24h40v24h56l10-120h8l4-36 4 36h8l10 120h60v-40h44v40h30v-80h50v80h40v-44h50v44h30v-64h46v64h40v-96h50v96h36v-36h46v36h30v44z"
      />
      <g className="skyline-windows">
        {WINDOWS.map(([x, y]) => (
          <rect key={`${x}-${y}`} x={x} y={y} width="6" height="9" rx="1" />
        ))}
      </g>
    </svg>
  );
}

/** A blossom tree: a short trunk and a cloud of petals. */
export function Tree({ className = "" }: { className?: string }) {
  return (
    <svg
      className={`tree ${className}`}
      viewBox="0 0 120 130"
      aria-hidden="true"
      focusable="false"
    >
      <path className="tree-trunk" d="M56 130c2-22 0-36-6-52l8-3c3 9 5 15 6 22 2-9 6-16 12-22l6 5c-9 10-13 26-12 50z" />
      <g className="tree-crown">
        <circle cx="36" cy="54" r="24" />
        <circle cx="62" cy="38" r="28" />
        <circle cx="88" cy="56" r="22" />
        <circle cx="58" cy="66" r="20" />
      </g>
      <g className="tree-light">
        <circle cx="50" cy="32" r="12" />
        <circle cx="82" cy="48" r="9" />
        <circle cx="32" cy="50" r="8" />
      </g>
    </svg>
  );
}

/** A few petals (light theme) or sparks (dark theme) drifting across a scene. */
export function Petals() {
  return (
    <div className="petals" aria-hidden="true">
      {Array.from({ length: 9 }, (_, i) => (
        <span key={i} className="petal" />
      ))}
    </div>
  );
}
