// The crawler's mascot: one small yellow robot with a dark visor and glowing
// eyes, drawn in SVG, in the mood of what it stands for. One character, six
// states: workers idle and work; pages finish (happy, holding a book), wait in
// the dead-letter queue (holding an envelope), retry (dizzy) or fail (fallen,
// X-eyed). Colours come from CSS variables, so both themes work.

export type Mood = "idle" | "working" | "done" | "waiting" | "retrying" | "dead";

export function Robot({ mood, size = 40 }: { mood: Mood; size?: number }) {
  return (
    <svg
      className={`robot robot-${mood}`}
      viewBox="0 0 64 76"
      width={size}
      height={(size * 76) / 64}
      aria-hidden="true"
      focusable="false"
    >
      <ellipse cx="32" cy="72" rx="17" ry="3" className="robot-shadow" />
      <g className="robot-figure">
        {/* antenna */}
        <line x1="32" y1="5" x2="32" y2="12" className="robot-line" />
        <circle cx="32" cy="5" r="3.4" className="robot-light" />
        {/* ear pieces */}
        <rect x="4" y="23" width="9" height="15" rx="4.5" className="robot-ear" />
        <rect x="51" y="23" width="9" height="15" rx="4.5" className="robot-ear" />
        {/* body, behind the head */}
        <rect x="20" y="44" width="24" height="20" rx="8" className="robot-body" />
        <rect x="26.5" y="52" width="11" height="6.5" rx="2.2" className="robot-panel" />
        {/* arms */}
        <path d="M20.5 51q-6 2.5-6.5 9" className="robot-limb" />
        <path d="M43.5 51q6 2.5 6.5 9" className="robot-limb" />
        {/* feet */}
        <rect x="21" y="62" width="9" height="7" rx="3.5" className="robot-foot robot-foot-left" />
        <rect x="34" y="62" width="9" height="7" rx="3.5" className="robot-foot robot-foot-right" />
        {/* head */}
        <rect x="9" y="11" width="46" height="37" rx="16" className="robot-body" />
        <path d="M17 19q4-5 12-5.5" className="robot-shine" />
        <rect x="15" y="19" width="34" height="22" rx="10" className="robot-visor" />
        <Face mood={mood} />
        <Prop mood={mood} />
      </g>
      <Extras mood={mood} />
    </svg>
  );
}

function Face({ mood }: { mood: Mood }) {
  switch (mood) {
    case "dead":
      return <path d="M21 26l6 6m0-6l-6 6M37 26l6 6m0-6l-6 6" className="robot-eye-line" />;
    case "done": // eyes closed in a smile
      return (
        <>
          <path d="M21 31q3.5-5 7 0M36 31q3.5-5 7 0" className="robot-eye-line" />
          <path d="M28.5 35.5q3.5 2.6 7 0" className="robot-eye-line thin" />
        </>
      );
    case "working": // focused
      return (
        <>
          <path d="M20.5 27.5l7-2.2" className="robot-eye-line thin" />
          <path d="M43.5 27.5l-7-2.2" className="robot-eye-line thin" />
          <ellipse cx="24.5" cy="31.2" rx="3.4" ry="2.9" className="robot-eye" />
          <ellipse cx="39.5" cy="31.2" rx="3.4" ry="2.9" className="robot-eye" />
        </>
      );
    case "waiting": // looking up, a little worried
      return (
        <>
          <circle cx="24.5" cy="28" r="3.2" className="robot-eye" />
          <circle cx="39.5" cy="28" r="3.2" className="robot-eye" />
          <path d="M29 36q3-1.8 6 0" className="robot-eye-line thin" />
        </>
      );
    case "retrying": // dizzy rings
      return (
        <g className="robot-eye-line thin" fill="none">
          <circle cx="24.5" cy="30" r="4.2" />
          <circle cx="24.5" cy="30" r="1.4" />
          <circle cx="39.5" cy="30" r="4.2" />
          <circle cx="39.5" cy="30" r="1.4" />
        </g>
      );
    default:
      return (
        <>
          <circle cx="24.5" cy="29.5" r="3.6" className="robot-eye" />
          <circle cx="39.5" cy="29.5" r="3.6" className="robot-eye" />
          <path d="M29 35.5q3 2 6 0" className="robot-eye-line thin" />
        </>
      );
  }
}

/** What the robot holds, in front of its body. */
function Prop({ mood }: { mood: Mood }) {
  switch (mood) {
    case "done": // an open book, carried home
      return (
        <g className="prop-book">
          <path d="M18 49.5q7-3 14 0v14q-7-3-14 0z" />
          <path d="M46 49.5q-7-3-14 0v14q7-3 14 0z" />
          <path d="M21.5 54q4-1.4 7.5-.4M21.5 58q4-1.4 7.5-.4M42.5 54q-4-1.4-7.5-.4M42.5 58q-4-1.4-7.5-.4" className="prop-print" />
        </g>
      );
    case "waiting": // a letter nobody could deliver
      return (
        <g className="prop-letter">
          <rect x="19" y="50" width="26" height="15" rx="2" />
          <path d="M19.5 51l12.5 8 12.5-8" className="prop-letter-flap" />
        </g>
      );
    case "working": // a page in hand
      return (
        <g className="prop-page">
          <rect x="22" y="48.5" width="20" height="16" rx="2" />
          <path d="M26 53.5h12M26 57h12M26 60.5h7" className="prop-print" />
        </g>
      );
    default:
      return null;
  }
}

/** Marks around the robot that are not part of its body. */
function Extras({ mood }: { mood: Mood }) {
  if (mood === "retrying") {
    return (
      <g className="robot-stars">
        <path d="M8 9l1.3 2.9 3 .5-2.2 2.1.5 3.1L8 16.2l-2.6 1.4.5-3.1-2.2-2.1 3-.5z" />
        <path d="M56 6l1 2.2 2.3.4-1.7 1.6.4 2.4L56 11.5l-2 1.1.4-2.4-1.7-1.6 2.3-.4z" />
      </g>
    );
  }
  if (mood === "waiting") {
    return (
      <text x="54" y="13" className="robot-mark">
        ?
      </text>
    );
  }
  return null;
}
